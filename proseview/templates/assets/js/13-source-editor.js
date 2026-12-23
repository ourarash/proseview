// A native textarea with a syntax overlay, optional physical line numbers and
// column guide. No scene globals, saving, validation, or keyboard bindings.
var SourceEditor = (function() {
    var instances = new WeakMap();
    function node(tag, className, text) {
        var el = document.createElement(tag);
        if (className) el.className = className;
        if (text != null) el.textContent = text;
        return el;
    }

    function create(options) {
        var value = String(options.value == null ? '' : options.value);
        var startLine = Number.isInteger(options.startLine) && options.startLine > 0 ? options.startLine : 1;
        var editable = !!options.editable, disposed = false, current = null, ready;
        var box = node('div','source-editor'); box.dataset.editable = String(editable);
        var paint = node('pre',editable ? 'source-editor-highlight' : '');
        var code = node('code'); paint.appendChild(code); box.appendChild(paint);
        var field = paint, gutter = null, guide = null;
        if (editable) {
            paint.setAttribute('aria-hidden','true');
            field = node('textarea'); field.value = value; field.wrap = 'soft'; field.spellcheck = false;
            field.setAttribute('autocapitalize','off'); field.setAttribute('autocorrect','off');
            field.setAttribute('aria-label',options.label || 'Source text'); field.rows = 1;
            box.appendChild(field);
        }
        if (options.lineNumbers !== false) {
            gutter = node('div','source-editor-line-numbers'); gutter.setAttribute('aria-hidden','true');
            box.appendChild(gutter);
        }

        function syncScroll() {
            if (guide) guide.style.transform = 'translateX(' + (-field.scrollLeft) + 'px)';
            if (gutter) gutter.style.transform = 'translateY(' + (-field.scrollTop) + 'px)';
            if (editable) paint.style.transform = 'translate(' + (-field.scrollLeft) + 'px,' + (-field.scrollTop) + 'px)';
        }
        function sync() {
            if (disposed) return;
            var text = editable ? field.value : value;
            if (text === current) return;
            current = text; box.dataset.sourceValue = text;
            if (gutter) {
                var rows = text.split(/\r\n|\r|\n/), fragment = document.createDocumentFragment();
                box.style.setProperty('--source-editor-line-number-width',String(startLine + rows.length - 1).length + 'ch');
                // Each row mirrors its line's text so the number sits beside the
                // line's wrapped height; there is no cheaper way to measure it.
                rows.forEach(function(line,index) {
                    var row = node('div','source-editor-numbered-line');
                    row.append(node('span','source-editor-line-number',String(startLine + index)),
                        node('span','source-editor-line-measure',line || '\u200b'));
                    fragment.appendChild(row);
                });
                gutter.replaceChildren(fragment);
            } else box.style.setProperty('--source-editor-content-left','12px');
            ready = SourceSyntax.render(code,text,options.language || 'markdown');
            syncScroll();
        }
        function setValue(text) {
            value = String(text);
            // Never assign the textarea value during ordinary input: keep the
            // browser's selection, undo stack, and IME composition intact.
            if (editable && field.value !== value) field.value = value;
            sync();
        }
        function setMargin(margin) {
            if (margin != null && !guide) {
                guide = node('span','source-editor-column-guide'); guide.setAttribute('aria-hidden','true');
                box.appendChild(guide);
            }
            if (guide) {
                guide.hidden = margin == null;
                if (margin != null) box.style.setProperty('--source-editor-column',margin);
            }
        }
        field.addEventListener('scroll',syncScroll);
        if (editable) field.addEventListener('input',sync);
        setMargin(options.margin); sync();
        var controller = {
            element:box, field:field, setValue:setValue, setMargin:setMargin,
            getValue:function() { return editable ? field.value : value; },
            get ready() { return ready; },
            destroy:function() {
                disposed = true; SourceSyntax.cancel(code);
                field.removeEventListener('scroll',syncScroll); field.removeEventListener('input',sync);
                instances.delete(box);
            }
        };
        instances.set(box,controller); return controller;
    }
    return {create:create, get:function(element) { return instances.get(element); }};
})();
