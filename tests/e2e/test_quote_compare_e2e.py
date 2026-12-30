"""Quote previews use the existing diff viewer without modifying the scene."""
import pytest

expect = pytest.importorskip('playwright.sync_api').expect
from .conftest import SCENE_REL
from .test_browser_e2e import CHANGED_SENTENCE, OPENED_SENTENCE, enter_edit_mode
from .test_group_recap_e2e import seed_recap

pytestmark = pytest.mark.e2e_browser


@pytest.mark.parametrize('width', [1440, 800])
def test_quote_comparison_shows_only_changed_words_and_preserves_chat_position(page, server, tmp_path, width):
    page.set_viewport_size({'width': width, 'height': 1000})
    pane, _ = seed_recap(page, server)
    saved = server.scene_path().read_text()
    pane.get_by_role('button', name='Latest recap', exact=True).click()
    card = pane.locator('.group-edit-card').first
    controls = card.locator('.discuss-quote-actions')
    button = controls.nth(1).get_by_role('button', name='Compare', exact=True)
    button.scroll_into_view_if_needed()
    top = pane.locator('#groupBody').evaluate('el=>el.scrollTop')
    page.screenshot(path=str(tmp_path / 'quote-compare-entry.png'))
    button.click()
    overlay = page.locator('#diffModalOverlay')
    expect(overlay).to_be_visible()
    expect(overlay.locator('#diffModalTitle')).to_have_text('Compare passage')
    expect(overlay.locator('.pd-sides')).to_contain_text('Current scene')
    expect(overlay.locator('.pd-sides')).to_contain_text('Suggested text')
    expect(overlay.locator('.pd-split .pd-change .pd-cell').nth(0)).to_contain_text(OPENED_SENTENCE)
    expect(overlay.locator('.pd-split .pd-change .pd-cell').nth(1)).to_contain_text(CHANGED_SENTENCE)
    assert overlay.locator('.pd del').count() > 0
    assert overlay.locator('.pd ins').count() > 0
    expect(overlay.locator('#diffWordCount')).to_be_visible()
    assert 'The loft smelled' not in overlay.locator('#diffModalContent').inner_text()
    assert overlay.locator('input[type=checkbox]:visible').count() == 0
    assert overlay.locator('.diff-modal').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path=str(tmp_path / 'quote-compare.png'))
    overlay.get_by_role('slider', name='Text size', exact=True).focus()
    page.keyboard.press('ArrowRight')
    expect(overlay.locator('.pd-change .pd-cell').first).to_have_css('font-size', '19px')
    overlay.get_by_role('button', name='Inline', exact=True).click()
    expect(overlay.locator('.pd.pd-inline')).to_be_visible()
    assert overlay.locator('.pd.pd-inline del').count() > 0
    assert overlay.locator('.pd.pd-inline ins').count() > 0
    page.keyboard.press('Escape')
    expect(overlay).to_be_hidden()
    expect(button).to_be_focused()
    assert abs(pane.locator('#groupBody').evaluate('el=>el.scrollTop') - top) < 2
    assert server.scene_path().read_text() == saved
    controls.nth(0).get_by_role('button', name='Compare', exact=True).click()
    expect(overlay.locator('#diffModalContent')).to_have_text('Matches the current scene.')
    page.keyboard.press('Escape')
    page.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    controls.nth(1).get_by_role('button', name='Copy quote', exact=True).click()
    assert page.evaluate('navigator.clipboard.readText()') == CHANGED_SENTENCE


def test_quote_comparison_uses_unsaved_target_text_without_saving_it(page, server):
    pane, _ = seed_recap(page, server)
    saved = server.scene_path().read_text()
    enter_edit_mode(page)
    current = 'She had changed the code yesterday.'
    page.evaluate('''({before, after}) => {
        let change = null;
        _pmView.state.doc.descendants((node, pos) => {
            if (node.isText && node.text.includes(before)) change = {from:pos+node.text.indexOf(before), to:pos+node.text.indexOf(before)+before.length};
        });
        _pmView.dispatch(_pmView.state.tr.insertText(after, change.from, change.to));
    }''', {'before': OPENED_SENTENCE, 'after': current})
    pane.get_by_role('button', name='Latest recap', exact=True).click()
    pane.locator('.group-edit-card').first.locator('.discuss-quote-actions').nth(1).get_by_role('button', name='Compare', exact=True).click()
    overlay = page.locator('#diffModalOverlay')
    expect(overlay.locator('.pd-sides')).to_contain_text('Current scene · unsaved')
    expect(overlay.locator('.pd-split .pd-change .pd-cell').nth(0)).to_contain_text(current)
    expect(overlay.locator('#diffModalSubtitleText')).to_contain_text('unsaved edits')
    expect(overlay.locator('.pd-split .pd-change .pd-cell').nth(1)).to_contain_text(CHANGED_SENTENCE)
    assert server.scene_path().read_text() == saved
    page.keyboard.press('Escape')
    assert page.evaluate('_pmDirty')


def test_source_linked_quotes_in_normal_chat_compare_other_files_and_report_missing_passages(page, server):
    target = server.root / 'plans' / 'structure-notes.md'
    target.write_text('The lamp was **green**.\n\nA quiet room.\n')
    pane, _ = seed_recap(page, server)
    page.evaluate('''() => {
        const node = document.createElement('div'); node.className='discuss-message'; node.id='normalCompare';
        renderDiscussMarkdown(node, '**Before:**\\n\\n> *The lamp was green.*\\n\\n[structure-notes.md · Line 1](plans/structure-notes.md#L1)\\n\\n**After:** Replace [structure-notes.md · Line 1](plans/structure-notes.md#L1):\\n\\n> The lamp was blue.');
        document.getElementById('groupBody').appendChild(node);
    }''')
    block = page.locator('#normalCompare')
    block.locator('.discuss-quote-actions').nth(1).get_by_role('button', name='Compare', exact=True).click()
    overlay = page.locator('#diffModalOverlay')
    expect(overlay.locator('.pd-sides')).to_contain_text('Current file')
    expect(overlay.locator('.pd-split .pd-change .pd-cell').nth(0)).to_have_text('The lamp was green.')
    expect(overlay.locator('.pd-split .pd-change .pd-cell').nth(1)).to_have_text('The lamp was blue.')
    assert page.evaluate('paths[curIdx]') == SCENE_REL
    page.keyboard.press('Escape')
    block.locator('blockquote').nth(1).evaluate("el=>{el.dataset.targetLine='99';el.dataset.targetEndLine='99';el._discussCompareOriginal='A nonexistent original passage.';}")
    block.locator('.discuss-quote-actions').nth(1).get_by_role('button', name='Compare', exact=True).click()
    expect(overlay.locator('#diffModalContent')).to_contain_text('Could not locate this passage')
    page.keyboard.press('Escape')


def test_a_file_is_loaded_when_opened_or_quoted_and_the_quote_is_then_judged(page, server):
    """The page lists other files without their text. A quote waits as a plain
    quote until its file arrives, then counts as a rewrite only if it is one."""
    target = server.root / 'plans' / 'structure-notes.md'
    target.write_text('The lamp was green.\n\nA quiet room.\n')
    seed_recap(page, server)
    path = 'plans/structure-notes.md'
    assert page.evaluate('p => [repoFileByPath[p].body, repoFileByPath[p].body_omitted]', path) == [None, True]
    draw = '''text => {
        document.getElementById('lazyQuote')?.remove();
        const node = document.createElement('div'); node.id = 'lazyQuote'; node.className = 'discuss-message';
        renderDiscussMarkdown(node, '> ' + text + '\\n\\n[structure-notes.md · Line 1](plans/structure-notes.md#L1)');
        document.body.appendChild(node);
        const quote = node.querySelector('blockquote');
        return [quote._discussMatchesSource, quote._discussProposedEdit];
    }'''
    assert page.evaluate(draw, 'The lamp was blue.') == [True, False]
    page.wait_for_function('p => typeof repoFileByPath[p].body === "string"', arg=path)
    assert page.evaluate(draw, 'The lamp was blue.') == [False, True]
    assert page.evaluate(draw, 'The lamp was green.') == [True, False]

    note = 'plans/other-notes.md'
    (server.root / note).write_text('# Other\n\nOnly on disk.\n')
    page.evaluate('p => { repoFileByPath[p] = {path: p, name: "other-notes.md", is_file: true, is_text: true, body: null, body_omitted: true}; previewRepoFile(p); }', note)
    expect(page.locator('#filePreviewBody')).to_contain_text('Only on disk.')


def test_a_file_that_loads_late_does_not_replace_the_scene_opened_since(page, server):
    page.goto(server.url('/'))
    held = []
    page.route('**/repo-file?*', lambda route: held.append(route))
    path = page.evaluate("Object.keys(repoFileByPath).find(p => repoFileByPath[p].body_omitted && !planFileMatch(p))")
    page.evaluate('p => { window.__late = previewRepoFile(p); }', path)
    page.wait_for_function("document.documentElement.dataset.view === 'file'")
    page.evaluate('p => openSceneModal(p)', SCENE_REL)
    expect(page.locator('#sceneModal')).to_be_visible()
    held[0].continue_()
    assert page.evaluate('() => window.__late') is None
    expect(page.locator('#sceneModal')).to_be_visible()
    assert page.evaluate('p => typeof repoFileByPath[p].body', path) == 'string'


def test_diff_modal_enforces_min_size_and_drags_cleanly_for_compare_and_expand_view(page, server):
    page.set_viewport_size({'width': 1440, 'height': 900})
    pane, _ = seed_recap(page, server)
    pane.get_by_role('button', name='Latest recap', exact=True).click()
    btn = pane.locator('.group-edit-card').first.locator('.discuss-quote-actions').nth(1).get_by_role('button', name='Compare', exact=True)
    btn.scroll_into_view_if_needed()
    btn.click()

    overlay = page.locator('#diffModalOverlay')
    modal = overlay.locator('.diff-review')
    expect(overlay).to_be_visible()
    expect(modal.locator('.pd-split')).to_be_visible()

    start_box = modal.bounding_box()
    assert start_box['height'] >= 419
    assert start_box['width'] >= 639

    title = modal.locator('#diffModalTitle')
    tbox = title.bounding_box()
    sx, sy = tbox['x'] + 20, tbox['y'] + tbox['height'] / 2
    page.mouse.move(sx, sy)
    page.mouse.down()
    page.mouse.move(sx + 120, sy + 80, steps=6)
    page.mouse.up()

    expect(overlay).to_be_visible()
    moved_box = modal.bounding_box()
    assert abs((moved_box['x'] - start_box['x']) - 120) <= 2
    assert abs((moved_box['y'] - start_box['y']) - 80) <= 2

    # Toggling Inline while open preserves the moved position.
    overlay.get_by_role('button', name='Inline', exact=True).click()
    expect(modal.locator('.pd.pd-inline')).to_be_visible()
    inline_box = modal.bounding_box()
    assert abs(inline_box['x'] - moved_box['x']) <= 2
    assert abs(inline_box['y'] - moved_box['y']) <= 2

    # Clicking directly on the backdrop outside the modal closes it.
    page.mouse.click(10, 10)
    expect(overlay).to_be_hidden()

    # Opening an after-chat Expand view starts fresh at full size and drags cleanly.
    page.evaluate("""() => {
        openCustomDiffModal({title: 'ch01/01-opening.md', subtitle: 'Saved'});
        document.getElementById('diffModalContent').innerHTML = '<div class="pd pd-inline"><p class="pd-cell">Short change.</p></div>';
    }""")
    expect(overlay).to_be_visible()
    expand_start = modal.bounding_box()
    assert expand_start['height'] >= 419
    assert expand_start['width'] >= 639
    assert abs(expand_start['x'] - start_box['x']) > 1 or abs(expand_start['y'] - start_box['y']) <= 40

    etbox = modal.locator('#diffModalTitle').bounding_box()
    ex, ey = etbox['x'] + 20, etbox['y'] + etbox['height'] / 2
    page.mouse.move(ex, ey)
    page.mouse.down()
    page.mouse.move(ex + 90, ey + 60, steps=6)
    page.mouse.up()
    expand_moved = modal.bounding_box()
    assert abs((expand_moved['x'] - expand_start['x']) - 90) <= 2
    assert abs((expand_moved['y'] - expand_start['y']) - 60) <= 2
    expect(overlay).to_be_visible()
