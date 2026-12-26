"""The What changed button opens the words written and cut, scene by scene."""
import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e_browser


def test_what_changed_opens_the_ledger(page, server):
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.goto(f"{server.base_url}#/tab/overview", wait_until="load")
    # The button runs openLedger(); this book has no git history, so it
    # shows no button, but the code behind it must still be there.
    page.evaluate("() => openLedger('record')")
    dialog = page.locator('#ledgerDialog')
    expect(dialog).to_be_visible()
    expect(dialog.locator('#ledgerBody')).not_to_contain_text('Measuring')
    expect(dialog.locator('#ledgerBody')).not_to_be_empty()
    assert not errors


def test_what_changed_draws_the_book_map(page, server):
    """The diagram puts each changed scene in book order, with its numbers
    in the line under the map, and Git's commits on a line to click."""
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.goto(f"{server.base_url}#/tab/overview", wait_until="load")
    first = page.evaluate("() => paths[0]")
    page.evaluate("""(first) => new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = '/assets/lazy/what-changed.js';
        s.onload = () => {
            const box = document.createElement('div');
            box.id = 'wcTest';
            // Above the app's panes, at the dialog's width.
            box.style.cssText = 'position:fixed;top:0;right:0;width:640px;z-index:100000;background:var(--surface-card)';
            document.body.appendChild(box);
            window.wcPicked = [];
            window.proseviewWhatChanged.render(box, {
                source: 'git', sha: 'b', period: 'today',
                commits: [{sha: 'b', date: '2026-12-20', subject: 'Newer'}, {sha: 'a', date: '2026-12-10', subject: 'Older'}],
                rows: [
                    {path: first, title: 'First', status: 'changed', written: 120, cut: 30, saved: 0, live: true},
                    {path: 'gone.md', title: 'Gone', status: 'removed', written: 0, cut: 50, saved: null, live: false},
                ],
            }, {onPick: (p) => window.wcPicked.push(p), onCommit: (sha) => window.wcPicked.push('commit:' + sha)});
            resolve();
        };
        s.onerror = reject;
        document.head.appendChild(s);
    })""", first)
    box = page.locator('#wcTest')
    expect(box.locator('.wc-scene[data-scene-path]')).to_have_count(1)
    expect(box.locator('.wc-scene.is-same')).to_have_count(page.evaluate("() => paths.length") - 1)
    expect(box.locator('.wc-detail')).to_contain_text('+120 written')
    expect(box.locator('.wc-removed')).to_contain_text('Gone')
    expect(box.locator('.wc-commit')).to_have_count(2)
    box.locator('.wc-commit').first.click()
    box.locator('.wc-scene[data-scene-path]').click()
    assert page.evaluate("() => window.wcPicked") == ['commit:a', first]
    assert not errors
