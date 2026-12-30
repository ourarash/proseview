"""Passage comparisons resolve real text and preserve the writer's current version."""
import pytest

from proseview.quote_compare import compare_passage


SCENE = '---\ntitle: Opening\n---\n\n# Opening\n\nThe room was quiet. She kept the key. The door stayed shut.\n\nHe waited.\n'


def test_compares_only_the_exact_before_span_and_preserves_source_line_numbers():
    result = compare_passage(SCENE, 'She hid the key.', original='She kept the key.', line=7)
    assert result['before'] == 'She kept the key.'
    assert result['after'] == 'She hid the key.'
    assert result['line'] == 7
    assert '@@ -7 +7 @@' in result['patch']
    assert 'room' not in result['patch'] and 'door' not in result['patch']


def test_markdown_and_wrapping_do_not_create_false_changes():
    result = compare_passage('A **quiet** room.\nA locked door.\n', 'A quiet room. A locked door.', line=1)
    assert result['matches']
    assert not compare_passage('A quiet room.\n\nA locked door.\n', 'A quiet room. A locked door.', line=1)['matches']


def test_unsaved_changes_to_the_target_passage_are_compared_without_including_its_neighbours():
    live = SCENE.split('# Opening\n\n')[1].replace('She kept the key.', 'She dropped the key.')
    result = compare_passage(SCENE, 'She hid the key.', original='She kept the key.', line=7, live=live, live_line_offset=6)
    assert result['before'] == 'She dropped the key.'
    assert result['after'] == 'She hid the key.'
    assert result['line'] == 7


def test_line_citation_selects_the_whole_paragraph_for_a_standalone_rewrite():
    result = compare_passage(SCENE, 'A completely different paragraph.', line=7)
    assert result['before'] == 'The room was quiet. She kept the key. The door stayed shut.'


def test_standalone_insertions_use_the_cited_anchor_even_when_the_new_text_exists_elsewhere():
    text = SCENE + '\nShe listened.\n'
    result = compare_passage(text, 'She listened.', line=7, kind='insert-after', prefer_line=True)
    assert result['before'] == 'The room was quiet. She kept the key. The door stayed shut.'
    assert result['after'].endswith('\n\nShe listened.')
    assert not result['matches']


def test_duplicate_quotes_require_an_unambiguous_source_citation():
    scene = 'She waited.\n\nShe waited.\n'
    with pytest.raises(ValueError, match='more than once'):
        compare_passage(scene, 'She left.', original='She waited.')
    with pytest.raises(ValueError, match='more than once'):
        compare_passage(scene, 'She left.', original='She waited.', line=99)
    assert compare_passage(scene, 'She left.', original='She waited.', line=3)['line'] == 3


def test_missing_or_stale_sources_do_not_compare_an_unrelated_passage():
    with pytest.raises(ValueError, match='Could not locate'):
        compare_passage(SCENE, 'She hid the key.', line=500)
    with pytest.raises(ValueError, match='has changed'):
        compare_passage(SCENE, 'The ship sailed.', original='At sea, the captain watched the dawn.', line=7)


def test_insertions_keep_the_existing_passage_and_cuts_remove_it():
    result = compare_passage(SCENE, 'She listened.', original='He waited.', line=9, kind='insert-after')
    assert result['after'] == 'He waited.\n\nShe listened.'
    assert '-He waited.' not in result['patch']
    result = compare_passage(SCENE, '', original='He waited.', line=9)
    assert result['after'] == ''
    assert '-He waited.' in result['patch']
    already = SCENE + '\nShe listened.\n'
    assert compare_passage(already, 'She listened.', original='He waited.', line=9, kind='insert-after')['matches']


def test_blank_line_between_paragraphs_resolves_as_adjacent_insertion():
    result = compare_passage(SCENE, 'She listened.', line=8, prefer_line=True)
    assert result['before'] == 'The room was quiet. She kept the key. The door stayed shut.'
    assert result['after'] == 'The room was quiet. She kept the key. The door stayed shut.\n\nShe listened.'
    assert result['line'] == 7
    assert result['operation'] == 'insert-after'
    assert not result['matches']
    with pytest.raises(ValueError, match='Could not locate'):
        compare_passage(SCENE, 'She listened.', line=2, prefer_line=True)
    scene_break = '---\ntitle: Opening\n---\n\n# Opening\n\nFirst beat.\n\n---\n\nSecond beat.\n'
    after_break = compare_passage(scene_break, 'Inserted beat.', line=10, prefer_line=True)
    assert after_break['before'] == 'Second beat.'
    assert after_break['operation'] == 'insert-before'
    with pytest.raises(ValueError, match='Could not locate'):
        compare_passage(scene_break, 'Inserted beat.', line=9, prefer_line=True)


def test_hard_wrapped_line_range_narrows_to_cited_lines_and_exact_diff_counts():
    from proseview.prose_diff import render_prose_diff

    lines = [
        '---',                                                      # 1
        'title: Opening',                                           # 2
        '---',                                                      # 3
        '',                                                         # 4
        *([''] * 34),                                               # 5..38
        "I never bought any of those endings. I've always had",     # 39
        'questions about this, a lot of them,',                     # 40
        'and one theory: what if the daily executions were only',   # 41
        'a rumor the king started to save his pride? Better to be', # 42
        'the king who kills his wives than the king whose wife laughed at him.', # 43
        'But who kills a young girl every day when the rumor gets', # 44
        'too loud to ignore?',                                      # 45
    ]
    doc = '\n'.join(lines) + '\n'
    quote = (
        'and one theory: what if the daily executions were only a rumor '
        'Shahryar started to save his pride? Better to be the king who kills '
        'his wives than the king whose wife laughed at him.'
    )
    res = compare_passage(doc, quote, line=41, end_line=43, prefer_line=True)
    assert 'I never bought' not in res['before']
    assert 'But who kills' not in res['before']
    assert res['line'] == 41
    assert res['end_line'] == 43
    html = render_prose_diff(res['before'], res['after'])
    assert 'data-added="1"' in html
    assert 'data-cut="2"' in html


def test_hard_wrapped_line_range_trims_outer_overhang_and_off_by_one_start():
    # Overhang on both cited outer lines (41 starts with "them,", 43 ends with "But who")
    overhang = '\n'.join([
        '---',
        'title: Opening',
        '---',
        '',
        *([''] * 34),
        "I never bought any of those endings. I've always had",
        'questions about this, a lot of',
        'them, and one theory: what if the daily executions were only',
        'a rumor the king started to save his pride? Better to be the',
        'king who kills his wives than the king whose wife laughed at him. But who',
        'kills a young girl every day when the rumor gets too loud to ignore?',
    ]) + '\n'
    quote = (
        'and one theory: what if the daily executions were only a rumor '
        'Shahryar started to save his pride? Better to be the king who kills '
        'his wives than the king whose wife laughed at him.'
    )
    res = compare_passage(overhang, quote, line=41, end_line=43, prefer_line=True)
    assert res['before'].startswith('and one theory:')
    assert res['before'].endswith('laughed at him.')
    assert 'them,' not in res['before']
    assert 'But who' not in res['before']

    # Off-by-one start: "and one theory:" wrapped onto the end of line 40 while citing 41-43
    off_by_one = '\n'.join([
        '---',
        'title: Opening',
        '---',
        '',
        *([''] * 34),
        "I never bought any of those endings. I've always had",
        'questions about this, a lot of them, and one theory:',
        'what if the daily executions were only a rumor the king started',
        'to save his pride? Better to be the king who kills his wives than',
        'the king whose wife laughed at him.',
        'But who kills a young girl every day when the rumor gets too loud to ignore?',
    ]) + '\n'
    res2 = compare_passage(off_by_one, quote, line=41, end_line=43, prefer_line=True)
    assert res2['before'].startswith('and one theory:')
    assert res2['before'].endswith('laughed at him.')
    assert 'I never bought' not in res2['before']
    assert 'But who kills' not in res2['before']


def test_unwrapped_paragraph_narrows_interior_mid_sentence_excerpt():
    doc = (
        "I never bought any of those endings. I've always had questions about this, a lot of them, "
        'and one theory: what if the daily executions were only a rumor the king started to save his '
        'pride? Better to be the king who kills his wives than the king whose wife laughed at him. '
        'But who kills a young girl every day when the rumor gets too loud to ignore?\n'
    )
    quote = (
        'and one theory: what if the daily executions were only a rumor '
        'Shahryar started to save his pride? Better to be the king who kills '
        'his wives than the king whose wife laughed at him.'
    )
    res = compare_passage(doc, quote, line=1, prefer_line=True)
    assert res['before'].startswith('and one theory:')
    assert res['before'].endswith('laughed at him.')
    assert 'I never bought' not in res['before']
    assert 'But who kills' not in res['before']


def test_narrowing_does_not_hide_intentional_sentence_cuts_or_full_rewrites():
    para = (
        'First sentence sets the room cleanly. '
        'Second sentence raises the stakes for the scene. '
        'Third sentence lands the twist at the end.'
    )
    doc = para + '\n'
    # Intentional cut of final sentence (starts at sentence 1, ends cleanly with ".")
    cut_end = 'First sentence sets the room cleanly. Second sentence raises the stakes for the scene.'
    assert compare_passage(doc, cut_end, line=1, prefer_line=True)['before'] == para

    # Intentional cut of opening sentence (starts capitalized at sentence 2, ends at paragraph end)
    cut_start = 'Second sentence raises the stakes for the scene. Third sentence lands the twist at the end.'
    assert compare_passage(doc, cut_start, line=1, prefer_line=True)['before'] == para

    # Single-line citation on line 1 of a hard-wrapped paragraph for a complete rewrite keeps full paragraph
    wrapped = (
        'First sentence sets the room cleanly.\n'
        'Second sentence raises the stakes for the scene.\n'
        'Third sentence lands the twist at the end.\n'
    )
    full_rewrite = 'An entirely different paragraph with new imagery and a fresh cadence.'
    res = compare_passage(wrapped, full_rewrite, line=1, prefer_line=True)
    assert 'First sentence' in res['before']
    assert 'Third sentence' in res['before']
    assert res['line'] == 1
    assert res['end_line'] == 3
