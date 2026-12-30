"""What Analysis counts as a word: prose only, never comments or markup."""

from proseview.lexical import count_words, prose_only


def test_count_words_skips_comments_footnote_marks_task_boxes_and_inner_emphasis():
    text = (
        "Three four[^1] five, _Un_important.\n\n"
        "- [ ] eight nine\n- [x] ten\n\n"
        "India %%secret note%% juliet <!-- hidden --> [[page|Kilo Lima]].\n\n"
        "[^1]: Twelve."
    )
    # Three four five Unimportant / eight nine ten / India juliet Kilo Lima / Twelve
    assert count_words(prose_only(text)) == 12
