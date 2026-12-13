"""Run the Overview cards' story-field save in Node with controlled requests.

The card may hold an old copy of a scene, so a save reads the scene again
first and refuses to write over a change made elsewhere to the same field.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS_DIR = Path(__file__).resolve().parents[1] / "proseview/templates/assets/js"

HARNESS = r"""
const assert = require('node:assert/strict');
const vm = require('node:vm');
const requests = [], toasts = [];
const c = {
    window: {}, paths: ['one.md'], curIdx: -1, _pmEditMode: false,
    contents: {'one.md': 'old'},
    meta: {},
    pvHeaders() { return {}; },
    sidebarShowToast(msg, isError) { toasts.push(msg); },
    fetch(url, init) {
        return new Promise((resolve) => requests.push({url, init, resolve}));
    },
};
vm.createContext(c);
vm.runInContext(SOURCE, c);
const flush = () => new Promise(setImmediate);
function sceneMeta(fmText, fm) {
    return {abs_path: '/book/one.md', mtime: 5, revision: 'r1', frontmatter_text: fmText, fm};
}
function respondJson(index, body, status) {
    requests[index].resolve({ok: (status || 200) < 400, status: status || 200, json: async () => body});
}
"""


def _run(scenario: str) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    editor = (JS_DIR / "40-prose-editor.js").read_text(encoding="utf-8")
    yaml_helpers = editor[editor.index("        function _formatYamlScalar("):editor.index("        function _extractScalarFromFmText(")]
    cards = (JS_DIR / "50-discard-confirm.js").read_text(encoding="utf-8")
    card_code = cards[cards.index("        // ── Overview scene cards"):cards.index("        function _rerenderOverviewCard(")]
    source = yaml_helpers + card_code
    script = "const SOURCE = " + json.dumps(source) + ";\n" + HARNESS + "\n(async () => {\n" + scenario + "\n})().catch((e) => { console.error(e); process.exit(1); });\n"
    result = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr or result.stdout


def test_card_text_unquotes_yaml_strings():
    _run(r"""
        assert.equal(c._cardText('"She asks: \\"why?\\""'), 'She asks: "why?"');
        assert.equal(c._cardText("'It''s late'"), "It's late");
        assert.equal(c._cardText('> folded text'), 'folded text');
        assert.equal(c._cardText(['Alice', 'Rabbit']), 'Alice, Rabbit');
        assert.equal(c._cardText([]), '');
        assert.equal(c._cardText(null), '');
    """)


def test_saving_a_field_rereads_the_scene_and_keeps_other_changes():
    _run(r"""
        c.meta['one.md'] = sceneMeta('status: draft\ngoal: Old goal', {status: 'draft', goal: 'Old goal'});
        const saved = c.saveSceneStoryField('one.md', 'goal', 'Old goal', 'New goal: run');
        await flush();
        assert.match(requests[0].url, /^\/scene-data\?path=one\.md/);
        // Someone changed the status since the card was drawn.
        respondJson(0, {meta: {'one.md': sceneMeta('status: revised\ngoal: Old goal', {status: 'revised', goal: 'Old goal'})},
                        contents: {'one.md': 'new'}});
        await flush();
        assert.equal(requests[1].url, '/save-scene');
        const body = JSON.parse(requests[1].init.body);
        assert.equal(body.frontmatter, 'status: revised\ngoal: "New goal: run"');
        assert.equal(body.content, null);
        assert.equal(body.open_mtime, 5);
        respondJson(1, {ok: true, mtime: 9, revision: 'r2'});
        assert.equal(await saved, true);
        const m = c.meta['one.md'];
        assert.equal(m.mtime, 9);
        assert.equal(m.fm.goal, 'New goal: run');
        assert.equal(m.fm.status, 'revised');
        assert.equal(c.contents['one.md'], 'new');
        assert.deepEqual(toasts, []);
    """)


def test_saving_refuses_when_the_same_field_changed_elsewhere():
    _run(r"""
        c.meta['one.md'] = sceneMeta('goal: Old goal', {goal: 'Old goal'});
        const saved = c.saveSceneStoryField('one.md', 'goal', 'Old goal', 'Mine');
        await flush();
        respondJson(0, {meta: {'one.md': sceneMeta('goal: Theirs', {goal: 'Theirs'})}});
        assert.equal(await saved, false);
        assert.equal(requests.length, 1, 'nothing saved');
        assert.equal(c.meta['one.md'].fm.goal, 'Theirs');
        assert.match(toasts[0], /goal changed in the file/);
    """)


def test_saving_refuses_a_list_field_and_an_open_edit():
    _run(r"""
        c.meta['one.md'] = sceneMeta('goal:\n  - a\n  - b', {goal: ['a', 'b']});
        const saved = c.saveSceneStoryField('one.md', 'goal', 'a, b', 'c');
        await flush();
        respondJson(0, {meta: {'one.md': c.meta['one.md']}});
        assert.equal(await saved, false);
        assert.equal(requests.length, 1);
        assert.match(toasts[0], /list or a block/);

        c.curIdx = 0; c._pmEditMode = true;
        assert.equal(await c.saveSceneStoryField('one.md', 'goal', 'a, b', 'c'), false);
        assert.equal(requests.length, 1, 'no request while the scene has open edits');
        assert.match(toasts[1], /open edits/);
    """)


def test_clearing_a_field_removes_it_and_a_conflict_is_reported():
    _run(r"""
        c.meta['one.md'] = sceneMeta('summary: Short\ngoal: G', {summary: 'Short', goal: 'G'});
        let saved = c.saveSceneStoryField('one.md', 'summary', 'Short', '');
        await flush();
        respondJson(0, {meta: {'one.md': c.meta['one.md']}});
        await flush();
        assert.equal(JSON.parse(requests[1].init.body).frontmatter, 'goal: G');
        respondJson(1, {ok: true, mtime: 6});
        assert.equal(await saved, true);
        assert.equal('summary' in c.meta['one.md'].fm, false);

        saved = c.saveSceneStoryField('one.md', 'goal', 'G', 'H');
        await flush();
        respondJson(2, {meta: {'one.md': c.meta['one.md']}});
        await flush();
        respondJson(3, {ok: false}, 409);
        assert.equal(await saved, false);
        assert.match(toasts[0], /changed on disk while saving/);
    """)
