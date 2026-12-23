// A source-position parser, loaded locally on first use. Keep language-specific
// grammar and token colors outside SourceSyntax and the reusable textarea.
SourceSyntax.registerLanguage('markdown', function() {
    return Promise.all([
        import('./vendor/source-markdown-1.8.3.mjs'),
        import('./vendor/source-highlight-1.2.5.mjs')
    ]).then(function(modules) {
        var markdown = modules[0], syntax = modules[1], tags = syntax.tags;
        var parser = markdown.parser.configure([markdown.GFM, {props:[syntax.styleTags({
            'HTMLTag HTMLBlock':tags.tagName
        })]}]);
        var highlighter = syntax.tagHighlighter([
            {tag:tags.heading, class:'syntax-heading'},
            {tag:tags.strong, class:'syntax-strong'},
            {tag:tags.emphasis, class:'syntax-emphasis'},
            {tag:tags.strikethrough, class:'syntax-strike'},
            {tag:tags.link, class:'syntax-link'},
            {tag:tags.url, class:'syntax-url'},
            {tag:tags.monospace, class:'syntax-code'},
            {tag:tags.comment, class:'syntax-comment'},
            {tag:tags.tagName, class:'syntax-html'},
            {tag:tags.character, class:'syntax-entity'},
            {tag:tags.escape, class:'syntax-escape'},
            {tag:tags.labelName, class:'syntax-label'},
            {tag:tags.string, class:'syntax-string'},
            {tag:tags.atom, class:'syntax-task'},
            {tag:[tags.processingInstruction,tags.contentSeparator], class:'syntax-punctuation'}
        ]);
        return {tokenize:function(text) {
            var ranges = [];
            syntax.highlightTree(parser.parse(text),highlighter,function(from,to,className) {
                ranges.push({from:from,to:to,className:className});
            });
            return ranges;
        }};
    });
});
