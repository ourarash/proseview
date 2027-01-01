"""An explicit paragraph edit may change its inline source and nothing else."""
import pytest

from proseview.paragraph_source import replace_paragraph

FIRST = 'The *same* paragraph beside [a link][ref].'
RAW = ('\ufeff---\ntitle: Scene\n---\n\n# Scene\n\n' + FIRST + '\n\n'
       '<!-- NOTE: preserve this -->\n\n' + FIRST + '\n\n[ref]: https://example.com\n')


@pytest.mark.parametrize('newline', ['\n','\r\n'])
def test_raw_edit_changes_only_the_explicit_duplicate(newline):
    raw = RAW.replace('\n',newline)
    result = replace_paragraph(raw,11,FIRST,'The **changed** paragraph\nbeside [a link][ref].')
    before, after = raw.rsplit(FIRST,1)
    assert result['content'] == before + 'The **changed** paragraph' + newline + 'beside [a link][ref].' + after
    assert result['content'].startswith(raw.split('<!-- NOTE:')[0])


@pytest.mark.parametrize('replacement', ['', '  ', 'First\n\nSecond', '# Heading', '- list item', '> quotation', '```\ncode\n```',
    '[new]: https://example.com\nRemaining paragraph', 'Heading\n---', '<div>block</div>'])
def test_structural_edits_are_refused(replacement):
    with pytest.raises(ValueError):
        replace_paragraph(RAW,7,FIRST,replacement)


def test_inline_markup_and_explicit_hard_break_are_supported():
    result = replace_paragraph(RAW,7,FIRST,'New **words** with `inline code`.  \nA second line.')
    assert result['after'] == 'New **words** with `inline code`.  \nA second line.\n'


def test_wrapping_only_cannot_change_words_or_markdown():
    with pytest.raises(ValueError,match='preserve'):
        replace_paragraph(RAW,7,FIRST,'New words.',formatting_only=True)
    result = replace_paragraph(RAW,7,FIRST,'The *same* paragraph\nbeside [a link][ref].',formatting_only=True)
    assert result['content'].count(FIRST) == 1


def test_mismatch_and_nonparagraph_source_lines_are_refused():
    with pytest.raises(ValueError,match='changed'):
        replace_paragraph(RAW,7,'Wrong paragraph','New paragraph.')
    with pytest.raises(ValueError):
        replace_paragraph(RAW,5,'# Scene','New paragraph.')


def test_final_newline_and_surrounding_blank_lines_are_preserved():
    raw = 'First paragraph.\n\n\nFinal paragraph. '
    result = replace_paragraph(raw,4,'Final paragraph. ','Changed final paragraph. ')
    assert result['content'] == 'First paragraph.\n\n\nChanged final paragraph. '


def test_reference_definition_outside_the_paragraph_is_untouched():
    out = replace_paragraph(RAW,7,FIRST,'New [link][ref] and *words*.')['content']
    assert out.endswith('[ref]: https://example.com\n')
    assert FIRST in out


def test_callout_source_edit_can_change_its_paragraphs_and_keeps_its_surroundings():
    original = '> [!email]\n> From: Lena Ortiz\n> Subject: The key\n>\n> It is under the planter.'
    wrapped = original.replace('under the planter.', 'under\n> the planter.')
    raw = 'Before.\n\n' + original + '\n\nAfter.\n'
    assert replace_paragraph(raw, 3, original, wrapped, formatting_only=True)['content'] == raw.replace(original, wrapped)
    edited = original + '\n>\n> Take it with you.'
    assert replace_paragraph(raw, 3, original, edited)['content'] == raw.replace(original, edited)
    with pytest.raises(ValueError, match='one callout'):
        replace_paragraph(raw, 3, original, original + '\n\nA new scene paragraph.')
