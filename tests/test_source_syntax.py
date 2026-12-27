"""The source highlighter parses Markdown and returns exact, safe source ranges."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'proseview/templates/assets/js'
VENDOR = ROOT / 'proseview/templates/vendor'

SCRIPT = r"""
import {readFileSync} from 'node:fs';
const syntax = new Function(readFileSync(SYNTAX, 'utf8') + '\nreturn SourceSyntax;')();
const adapter = readFileSync(ADAPTER, 'utf8').replaceAll("import('./vendor/", "import('" + VENDOR);
new Function('SourceSyntax', adapter)(syntax);
const {text, probes} = JSON.parse(readFileSync(0,'utf8'));
const ranges = await syntax.tokenize(text,'markdown');
let at=0, reconstructed='';
for (const range of ranges) {
    if (!(Number.isInteger(range.from) && range.from >= at && range.to > range.from && range.to <= text.length))
        throw new Error('Invalid range: ' + JSON.stringify(range));
    reconstructed += text.slice(at,range.from) + text.slice(range.from,range.to); at=range.to;
}
reconstructed += text.slice(at);
const coverage=probes.map(needle => {
    const from=text.indexOf(needle); if (from < 0) throw new Error('Missing probe: ' + needle);
    return Array.from({length:needle.length}, (_,i) => {
        const range=ranges.find(r => r.from <= from+i && r.to > from+i);
        return range ? range.className.split(' ') : [];
    });
});
console.log(JSON.stringify({reconstructed,coverage,ranges}));
""".replace('SYNTAX', json.dumps(str(ASSETS / '13-source-syntax.js'))).replace(
    'ADAPTER', json.dumps(str(ASSETS / '14-markdown-syntax.js'))).replace(
    'VENDOR', json.dumps(VENDOR.as_uri() + '/'))


def tokenize(text, *probes):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node is not installed')
    result = subprocess.run([node, '--input-type=module', '-e', SCRIPT],
        input=json.dumps({'text':text,'probes':probes}), text=True, encoding='utf-8', capture_output=True, check=False)
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data['reconstructed'] == text
    return data['coverage']


@pytest.mark.parametrize('text,needle,classes', [
    ('***one `two`***', 'two', ['syntax-strong','syntax-emphasis','syntax-code']),
    ('[**very _quiet_**](https://example.com/a_(b) "title")', 'quiet', ['syntax-link','syntax-strong','syntax-emphasis']),
    ('[label](https://example.com/a_(b) "a title")', 'https://example.com/a_(b)', ['syntax-link','syntax-url']),
    ('![**alt**](image.png "title")', 'image.png', ['syntax-url']),
    ('``a ` b``', 'a ` b', ['syntax-code']),
    ('*across\na soft line*', 'a soft line', ['syntax-emphasis']),
    ('~~old **words**~~', 'words', ['syntax-strike','syntax-strong']),
    ('[reference][id]\n\n[id]: /path "title"', '/path', ['syntax-url']),
    ('<https://example.com>', 'https://example.com', ['syntax-url']),
    ('Visit https://example.com.', 'https://example.com', ['syntax-url']),
    ('A &amp; B', '&amp;', ['syntax-entity']),
    ('A \\*literal\\*', '\\*', ['syntax-escape']),
    ('<!-- TODO: *not emphasis* -->', '*not emphasis*', ['syntax-comment']),
    ('<span title=">">literal</span>', '<span title=">">', ['syntax-html']),
    ('# A heading', 'A heading', ['syntax-heading']),
    ('Setext heading\n---', 'Setext heading', ['syntax-heading']),
    ('> quoted **words**', 'words', ['syntax-strong']),
    ('- [x] A task', '[x]', ['syntax-task']),
    ('1. A numbered item', '1.', ['syntax-punctuation']),
    ('| Header |\n| --- |\n| **cell** |', 'cell', ['syntax-strong']),
    ('~~~js\nconst value = "**literal**";\n~~~', '**literal**', ['syntax-code']),
    ('    indented *code*\n', '*code*', ['syntax-code']),
    ('---\n', '---', ['syntax-punctuation']),
    ('🌿 café\r\n\r\n**東京** and `λ`\r\n', '東京', ['syntax-strong']),
])
def test_commonmark_and_gfm_constructs_have_parser_ranges(text, needle, classes):
    coverage, = tokenize(text,needle)
    assert all(set(classes) <= set(char) for char in coverage), coverage


@pytest.mark.parametrize('text,plain', [
    ('foo_bar_baz', '_bar_'),
    ('\\*literal\\*', 'literal'),
    ('*unfinished', 'unfinished'),
    ('`*literal*`', '*literal*'),
    ('<!-- **comment** -->', '**comment**'),
    ('```md\n*literal*\n```', '*literal*'),
])
def test_literal_and_incomplete_markers_do_not_create_emphasis(text, plain):
    coverage, = tokenize(text,plain)
    assert all(not ({'syntax-emphasis','syntax-strong'} & set(char)) for char in coverage)


def test_vendored_syntax_graph_is_small_local_and_packaged():
    files = list(VENDOR.glob('source-*.mjs'))
    assert len(files) == 3
    assert sum(path.stat().st_size for path in files) < 90_000
    for path in files:
        source = path.read_text()
        assert 'sourceMappingURL' not in source
        for spec in re.findall(r'''(?:from|import)\s*['"]([^'"]+)['"]''', source):
            assert spec.startswith('./'), spec
            assert (VENDOR / spec).is_file()
    assert (VENDOR / 'source-syntax-LICENSE.txt').is_file()
    assert '"templates/vendor/*"' in (ROOT / 'pyproject.toml').read_text()
