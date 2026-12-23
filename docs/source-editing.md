# Shared source highlighting and editing

`SourceSyntax` and `SourceEditor` are plain JavaScript helpers in
`templates/assets/js/13-source-syntax.js` and `13-source-editor.js`. They have no
scene, file-saving, validation, or shortcut dependencies. The paragraph source
panel is one caller; other views can use the same controls and theme styles.

In the scene viewer, paragraph and list margin ranges open these source previews.
A list preview contains the whole list, including nested bullet or numbered lists
and the original indentation. List structure is edited in the existing scene
Edit mode; the inline paragraph writer remains limited to ordinary paragraphs.

```js
const editor = SourceEditor.create({
    value: markdown,
    language: 'markdown',
    editable: true,
    label: 'Document Markdown',
    startLine: 1,
    lineNumbers: true,
    margin: 80
});
container.appendChild(editor.element);
editor.field.addEventListener('input', () => {
    updateDraft(editor.getValue());
});
await editor.ready;
```

Omit `editable` for a source preview. Line numbers can be disabled; omit `margin`
for no column guide. `setValue(text)` updates programmatically, `setMargin(n)`
changes the guide, and `setMargin(null)` hides it. `SourceEditor.get(element)`
returns a mounted controller. Call `destroy()` before disposing of a controller
that an owning view retains. The controller's `ready` promise describes its
latest paint and resolves to `false` if plain text was used as a fallback.

Typing uses the native textarea and its input events. Highlighting replaces only
the separate, inaccessible paint layer, preserving selection, native undo and
composition. The gutter tracks physical source newlines; soft visual wraps do
not add line numbers. Syntax colors never change font metrics or render HTML.
As with any textarea, editable values use LF newlines; the saving layer owns the
file's newline convention, backups, and conflict protection.

For highlighting without an editor, use
`await SourceSyntax.render(codeElement, text, 'markdown')`. To add a language,
register a loader that returns `{tokenize(text)}`. Tokenization returns sorted,
nonoverlapping `{from, to, className}` ranges in JavaScript UTF-16 offsets.
Classes use the shared `syntax-*` theme styles. The renderer inserts text nodes
and spans, preserves all original characters, ignores stale asynchronous paints,
and falls back to plain text on load or parser failure.

The Markdown adapter (`14-markdown-syntax.js`) uses
[`@lezer/markdown`](https://code.haverbeke.berlin/lezer/markdown) with CommonMark
and GFM syntax, including nested inline markup, block structure, tables, tasks,
links, HTML and comments. It colors fenced code as Markdown code; it does not
load programming-language parsers or YAML highlighting. Like an editor, its
reference-link highlighting is permissive and does not validate destinations.

Three pinned parser modules are vendored under `templates/vendor/source-*.mjs`
and loaded from this origin only when first needed. Their combined size is
72,986 bytes (25,291 gzip bytes); the server may serve them uncompressed. No
CodeMirror editor is included. `scripts/vendor_source_syntax.py` refreshes the
pins and MIT license notices deliberately; it never runs in the application.
