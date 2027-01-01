"""Formatting changes must preserve both literal inline source and Markdown."""
from pathlib import Path

import pytest

from proseview.cli import main
from proseview.config import Config, ConfigError
from proseview.server import render_scene_diff_html, save_scene_content
from proseview.wrapping import rewrap_markdown, wrapping_equivalent

PROSE = ('She kept the *folded letter* beside [the window](https://example.com/a_(b) "A title") '
         'and typed `do not split this code` before she turned toward the quiet hallway. ')


@pytest.mark.parametrize("ending", ["", "\n", "\r\n"])
def test_reflow_preserves_inline_source_endings_and_is_idempotent(ending):
    raw = PROSE + 'Café, 東京, and a 🌿.' + ending
    result = rewrap_markdown(raw, 72)
    assert result["changed_paragraphs"] == 1
    out = result["content"]
    assert wrapping_equivalent(raw, out)
    assert '[the window](https://example.com/a_(b) "A title")' in out
    assert '`do not split this code`' in out
    assert out.endswith(ending) if ending else not out.endswith(("\r", "\n"))
    if ending == "\r\n":
        assert "\n" not in out.replace("\r\n", "")
    assert rewrap_markdown(out, 72)["content"] == out


def test_protected_blocks_and_frontmatter_are_byte_for_byte():
    protected = ('\ufeff---\ntitle: A very long title that must stay exactly as typed in the YAML header\n---\n\n'
                 '# Heading\n\n> ' + PROSE + '\n\n- ' + PROSE + '\n\n'
                 '```md\n' + PROSE + '\n```\n\n'
                 '| one | two |\n| --- | --- |\n| ' + PROSE + ' | cell |\n\n'
                 '<!-- NOTE: ' + PROSE + ' -->\n\n'
                 '> [!letter] Letter\n> ' + PROSE + ' \n> Signed.\n\n')
    raw = protected + PROSE + '\n'
    result = rewrap_markdown(raw, 72)
    assert result['content'].startswith(protected)
    assert result['changed_paragraphs'] == 1
    assert wrapping_equivalent(raw, result['content'])


@pytest.mark.parametrize('header', [
    '> [!letter] A letter\n',
    '> [!email]\n> From: Lena Ortiz\n> Subject: The spare key\n>\n',
])
@pytest.mark.parametrize('newline', ['\n', '\r\n'])
def test_callout_wrapping_preserves_the_marker_header_and_quote_prefixes(header, newline):
    raw = (PROSE.rstrip() + '\n\n' + header + '> ' + PROSE.rstrip() + '\n\nAfter.\n').replace('\n', newline)
    result = rewrap_markdown(raw, 72)
    assert result['changed_paragraphs'] == 2
    callout, = result['callouts']
    assert callout['line'] == 3 and callout['preview_line'] > 3
    assert callout['before'].startswith(header.replace('\n', newline))
    assert callout['after'].startswith(header.replace('\n', newline))
    assert all(row.startswith('>') and len(row) <= 72 for row in callout['after'].splitlines())
    assert result['content'].endswith(newline * 2 + 'After.' + newline)
    assert wrapping_equivalent(raw, result['content'])
    assert wrapping_equivalent(result['content'], raw)
    assert rewrap_markdown(result['content'], 72)['content'] == result['content']


@pytest.mark.parametrize('raw', [PROSE + '  \nIntentional hard break.\n',
                                PROSE + '\\\nIntentional hard break.\n',
                                PROSE + ' <span>literal HTML</span>\n',
                                PROSE + ' [[Unmodeled wiki link]]\n',
                                PROSE + ' `code with\na newline`\n',
                                PROSE + ' [a multiline\nlink](example.md)\n'])
def test_ambiguous_or_explicit_layout_is_kept(raw):
    result = rewrap_markdown(raw, 72)
    assert result['content'] == raw
    assert result['skipped_paragraphs'] == 1


def test_existing_short_lines_blank_lines_and_trailing_spaces_stay():
    short = 'A short first line\nand a second.\n\n\n'
    raw = short + PROSE + 'A final sentence. \n\n'
    out = rewrap_markdown(raw, 80)['content']
    assert out.startswith(short)
    assert out.endswith('sentence. \n\n')
    assert wrapping_equivalent(raw, out)


@pytest.mark.parametrize('newline', ['\n','\r\n'])
def test_explicit_rewrap_fills_short_lines_without_changing_words_or_hard_breaks(newline):
    prose = ('"Sure," I said, keeping a straight face. "That noise is from your old hard\n'
             'drive.\n'
             'I will put in an SSD, and you will never hear it again. Email your budget."\n')
    protected = '\nA deliberate hard break.  \nThe next line stays here.\n'
    raw = (prose + protected).replace('\n',newline)
    assert all(len(line) <= 80 for line in raw.splitlines())
    assert rewrap_markdown(raw,80)['content'] == raw
    result = rewrap_markdown(raw,80,reflow_short_lines=True)
    assert result['changed_paragraphs'] == 1
    assert 'drive. I will put in an SSD' in result['content']
    assert result['content'].endswith(protected.replace('\n',newline))
    assert wrapping_equivalent(raw,result['content'])
    assert rewrap_markdown(result['content'],80,reflow_short_lines=True)['content'] == result['content']


@pytest.mark.parametrize('before,after', [('A line  \nb', 'A line   b'),
    ('A line\n\nB', 'A line  B'), ('Words before - a list item', 'Words before\n- a list item'),
    ('Words before # heading', 'Words before\n# heading'),
    ('A [link](one)', 'A [link](two)'), ('a  b', 'a b'),
    ('---\ntitle: One\n---\n\n' + PROSE, '---\ntitle: Two\n---\n\n' + PROSE)])
def test_equivalence_refuses_meaningful_changes(before, after):
    assert not wrapping_equivalent(before, after)


def test_new_line_cannot_create_markdown_block_syntax():
    raw = 'A paragraph with enough words to fill the available width - 1. # remains ordinary prose. ' * 3
    result = rewrap_markdown(raw, 40)
    assert wrapping_equivalent(raw, result['content'])
    assert not any(line.startswith(('- ', '1. ', '# ')) for line in result['content'].splitlines())


def test_automatic_save_formats_only_new_or_edited_paragraphs(tmp_path):
    target = tmp_path / 'manuscript' / 'ch01' / 'scene.md'
    target.parent.mkdir(parents=True)
    original = '---\ntitle: Scene\n---\n\n# Scene\n\n' + PROSE + '\n\nUnedited end.\n'
    target.write_text(original)
    Config(wrap_on_save=True, wrap_width=72).save(tmp_path)
    content = PROSE + '\n\n' + PROSE.replace('She kept', 'She opened')
    save_scene_content(str(target), content, target.stat().st_mtime, str(tmp_path))
    out = target.read_text()
    assert out.startswith(original.split('Unedited end.')[0])
    assert 'She opened' in out
    assert PROSE.replace('She kept', 'She opened') not in out
    assert wrapping_equivalent(content, out.split('# Scene\n\n')[1].rstrip('\n'))


def test_only_verified_wrapping_is_collapsed_in_history():
    after = rewrap_markdown(PROSE, 72)['content']
    assert '<details class="source-wrap-history">' in render_scene_diff_html(PROSE, after)
    assert '<details class="source-wrap-history">' not in render_scene_diff_html('words - item', 'words\n- item')


def test_long_token_is_indivisible():
    raw = 'Opening words ' + 'x' * 180 + ' more words at the end.'
    result = rewrap_markdown(raw, 40)
    assert 'x' * 180 in result['content']
    assert wrapping_equivalent(raw, result['content'])
    assert rewrap_markdown(result['content'], 40)['content'] == result['content']


def test_link_title_with_parentheses_stays_indivisible():
    link = '[a long linked phrase](https://example.com/path "A ) title with several words")'
    raw = 'Some words before the link ' + link + ' followed by several more words to wrap.'
    out = rewrap_markdown(raw, 40)['content']
    assert link in out
    assert wrapping_equivalent(raw, out)


@pytest.mark.parametrize('value', [True, '80', 39, 201, None])
def test_invalid_width_is_rejected(value):
    with pytest.raises(ValueError):
        rewrap_markdown(PROSE, value)


def test_config_round_trip_and_strict_types(tmp_path):
    Config(wrap_width=100, wrap_on_save=True).save(tmp_path)
    assert Config.load(tmp_path).wrap_width == 100
    assert Config.load(tmp_path).wrap_on_save is True
    with pytest.raises(ConfigError):
        Config._from_raw({'wrap_on_save': 'false'})


def test_cli_check_apply_backup_and_crlf_preservation(tmp_path, capsys):
    target = tmp_path / 'manuscript' / 'scene.md'
    target.parent.mkdir()
    raw = ('---\ntitle: Scene\n---\n\n# Scene\n\n' + PROSE + '\n').replace('\n', '\r\n').encode()
    target.write_bytes(raw)
    args = ['format', 'manuscript/scene.md', '--root', str(tmp_path)]
    assert main(args + ['--check']) == 1
    assert target.read_bytes() == raw
    assert main(args) == 0
    assert target.read_bytes() != raw
    assert b'\n' not in target.read_bytes().replace(b'\r\n', b'')
    assert list((tmp_path / '.proseview' / 'backups').rglob('*.json'))
    assert main(args + ['--check']) == 0
    assert main(['format', '../outside.md', '--root', str(tmp_path)]) == 2
