from __future__ import annotations

import time
from pathlib import Path

import pytest

from proseview.discuss import ContextError, DiscussManager
from proseview.craft import craft_guides, craft_review_contract, lane_name
from .transport_fakes import CodexFakeClient


def _manager(tmp_path: Path, monkeypatch):
    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    root = tmp_path / 'novel'
    manuscript = root / 'manuscript'
    manuscript.mkdir(parents=True)
    (manuscript / 'scene.md').write_text('---\npov: STALE_CHARACTER_MARKER\n---\n# A choice\n\nShe put the key on the table.\n')
    (manuscript / 'z-next.md').write_text('# Next\n\nUNSELECTED_NEIGHBOR_MARKER\n')
    custom_skill = root / '.proseview/skills/craft_mckee/SKILL.md'
    custom_skill.parent.mkdir(parents=True)
    custom_skill.write_text('---\nname: craft_mckee\n---\n\nSuggested fixes & replacements: label each fix with checklist item numbers.\n')
    clients = []
    manager = DiscussManager(root, client_factory=lambda callback, _agent=None: clients.append(CodexFakeClient(callback)) or clients[-1])
    cid = manager.open({'kind': 'scene', 'path': 'scene.md'})['conversation_id']
    return manager, cid, clients, custom_skill


def test_craft_context_and_lane_names_reach_prompt_even_with_custom_skill(tmp_path: Path, monkeypatch):
    manager, cid, clients, custom_skill = _manager(tmp_path, monkeypatch)
    custom_prompt = custom_skill.read_text()
    try:
        manager.submit(
            cid, client_request_id='named-lanes', question='', action_id='craft_mckee',
            action_scope='scene', scenes=['scene.md'], craft_focus='What is said and what is meant',
            craft_context='Family drama. The key is an offer of trust, not a practical request.',
            craft_lanes=['Desire', 'Resistance', 'Actions & reactions', 'Subtext', 'Change'],
            custom_instruction='Preserve the understatement.', include_frontmatter=False, include_adjacent=False,
        )
        deadline = time.monotonic() + 3
        while not clients[0].prompts and time.monotonic() < deadline:
            time.sleep(.01)
        prompt = clients[0].prompts[0]
        assert 'Writer-supplied story context:\nFamily drama.' in prompt
        assert 'Focus: Subtext' in prompt
        assert 'Writer instructions:\nPreserve the understatement.' in prompt
        assert 'Selected lanes: Subtext. Stay within the selected lanes.' in prompt
        assert '**Lane: <name> — <why>**' in prompt
        # A writer's own skill is the editorial lens; the contract before it
        # says its format governs the output.
        assert 'If they conflict on format, follow this format.' in prompt
        assert prompt.index('this format governs the output') < prompt.index('label each fix with checklist item numbers')
        assert 'STALE_CHARACTER_MARKER' not in prompt
        assert 'UNSELECTED_NEIGHBOR_MARKER' not in prompt
        assert clients[0].turn_params[0]['sandboxPolicy']['type'] == 'readOnly'
        assert custom_skill.read_text() == custom_prompt
        asked = [m['text'] for m in manager.get_snapshot(cid)['messages'] if m['role'] == 'user']
        assert 'Writer-supplied story context:' in asked[-1]
    finally:
        manager.close()


@pytest.mark.parametrize('extra', [
    {'craft_context': 'x' * 8193},
    {'craft_lanes': 'Resistance'},
    {'craft_lanes': ['']},
    {'craft_lanes': ['x' * 401]},
    {'craft_lanes': ['Change'] * 13},
])
def test_craft_context_and_lane_names_are_bounded(tmp_path: Path, monkeypatch, extra):
    manager, cid, clients, _ = _manager(tmp_path, monkeypatch)
    try:
        with pytest.raises(ContextError):
            manager.submit(cid, client_request_id='invalid-context', question='', action_id='craft_mckee',
                           action_scope='scene', scenes=['scene.md'], **extra)
        assert not clients[0].prompts
    finally:
        manager.close()


def test_saved_story_context_survives_manager_restart_and_is_separate_per_scene(tmp_path: Path, monkeypatch):
    manager, _, _, _ = _manager(tmp_path, monkeypatch)
    root = manager.root
    assert manager.craft_story_context('scene.md') == ''
    notes = 'Family fiction. This scene starts a tentative reconnection.'
    assert manager.craft_story_context('scene.md', notes) == notes
    assert manager.craft_story_context('z-next.md') == ''
    manager.close()
    manager = DiscussManager(root, client_factory=lambda callback, _agent=None: CodexFakeClient(callback))
    try:
        assert manager.craft_story_context('scene.md') == notes
        with pytest.raises(ContextError):
            manager.craft_story_context('../outside.md', 'Do not write here')
        with pytest.raises(ContextError):
            manager.craft_story_context('scene.md', 'x' * 8193)
        assert manager.craft_story_context('scene.md', '') == ''
        assert not (root / '.proseview/craft-context.json').exists()
    finally:
        manager.close()


def test_review_contract_uses_the_same_principles_as_the_guide_and_covers_each_scene():
    for guide in craft_guides():
        contract = craft_review_contract(guide['id'], scene_count=3)
        for lane in guide['lanes']:
            assert lane_name(lane) in contract
            assert lane['summary'] in contract
            assert lane['brief'] in contract
            assert lane['spot'] not in contract
            focused = craft_review_contract(guide['id'], focus=lane['id'])
            assert 'Selected lanes: ' + lane_name(lane) + '.' in focused
            assert lane['summary'] in focused
        if guide['id'] != 'craft_lamott':
            assert 'how the selection works as a whole' in contract
            assert 'ready to paste' in contract


def test_plan_check_is_off_unless_the_writer_asks():
    """A note the writer has outgrown must not lead every review."""
    for guide in craft_guides():
        off = craft_review_contract(guide['id'])
        assert 'Writer-plan gap' not in off
        assert 'Notes and frontmatter are background, not requirements.' in off
        on = craft_review_contract(guide['id'], check_plan=True)
        assert '**Writer-plan gap**' in on
        assert 'Notes and frontmatter are background' not in on
        # No principle quietly asks for the note check the toggle governs.
        for lane in guide['lanes']:
            assert 'notes' not in lane['spot'].lower()
            assert 'writer notes' not in lane['summary'].lower()


def test_plan_check_reaches_the_prompt_receipt_and_context_inspector(tmp_path: Path, monkeypatch):
    manager, cid, clients, _custom_skill = _manager(tmp_path, monkeypatch)
    try:
        manager.submit(
            cid, client_request_id='plan-on', question='', action_id='craft_mckee',
            action_scope='scene', scenes=['scene.md'], craft_check_plan=True,
        )
        deadline = time.monotonic() + 3
        while not clients[0].prompts and time.monotonic() < deadline:
            time.sleep(.01)
        assert '**Writer-plan gap**' in clients[0].prompts[0]
        asked = [m for m in manager.get_snapshot(cid)['messages'] if m['role'] == 'user'][-1]
        assert 'Plan check: compare the draft with planned beats in my notes.' in asked['text']
        assert asked['context_sent']['check_plan'] is True
    finally:
        manager.close()


def test_plan_check_defaults_off_in_the_prompt(tmp_path: Path, monkeypatch):
    manager, cid, clients, _custom_skill = _manager(tmp_path, monkeypatch)
    try:
        manager.submit(cid, client_request_id='plan-off', question='', action_id='craft_mckee',
                       action_scope='scene', scenes=['scene.md'])
        deadline = time.monotonic() + 3
        while not clients[0].prompts and time.monotonic() < deadline:
            time.sleep(.01)
        assert 'Writer-plan gap' not in clients[0].prompts[0]
        asked = [m for m in manager.get_snapshot(cid)['messages'] if m['role'] == 'user'][-1]
        assert 'Plan check' not in asked['text']
        assert asked['context_sent']['check_plan'] is False
    finally:
        manager.close()


def test_generate_craft_example_default_and_book_context(tmp_path: Path, monkeypatch):
    import json
    from proseview.craft import generate_craft_example

    monkeypatch.setenv('XDG_STATE_HOME', str(tmp_path / 'state'))
    root = tmp_path / 'novel'
    manuscript = root / 'manuscript'
    manuscript.mkdir(parents=True)
    (manuscript / 'scene.md').write_text(
        '---\n'
        'title: Harbor Gate\n'
        'chapter: Chapter 1\n'
        'pov: Mira\n'
        'place: North Dock\n'
        'characters:\n  - Mira\n  - Hal\n'
        '---\n\n'
        'Mira checked the padlock twice before Hal stepped off the ferry.\n',
        encoding='utf-8',
    )

    seen_calls: list[dict] = []

    class _FakeClient:
        def request(self, method: str, params: dict):
            seen_calls.append({'method': method, 'params': dict(params)})
            if method == 'thread/start':
                return {'thread': {'id': 'ephemeral-craft-1'}}
            if method == 'turn/start':
                key = ('claude', 'ephemeral-craft-1')
                holder = _FakeManager._one_offs[key]
                holder.text = json.dumps({
                    'flat': 'Mira waited at the dock feeling anxious about Hal.',
                    'working': 'Mira tested the brass padlock three times before Hal cleared the gangplank.',
                    'why': 'Testing the padlock turns private dread into visible physical urgency.',
                })
                holder.done.set()
                return {'turn': {'id': 'turn-1'}}
            return {}

        def discard_ephemeral_thread(self, thread_id: str) -> None:
            seen_calls.append({'method': 'thread/discard', 'thread_id': thread_id})

    class _FakeManager:
        _one_offs: dict = {}

        def agents(self):
            return [{'id': 'claude', 'label': 'Claude', 'available': True}]

        def _client_for(self, _agent: str):
            return _FakeClient()

        def _thread_key(self, agent: str, tid: str):
            return (agent, tid)

    dm = _FakeManager()
    res = generate_craft_example(
        root,
        guide_id='craft_mckee',
        lane_id='want',
        style='book',
        scene_path='scene.md',
        agent='claude',
        model='claude-sonnet-4-6',
        effort='low',
        previous=['Devon sits at the cafe.'],
        discuss_manager=dm,
    )
    assert res['ok'] is True
    assert res['style'] == 'book'
    assert 'padlock' in res['working'].lower()
    assert res['model'] == 'claude-sonnet-4-6'
    assert res['effort'] == 'low'
    assert _FakeManager._one_offs == {}
    turn_call = next(c for c in seen_calls if c['method'] == 'turn/start')
    prompt_text = turn_call['params']['input'][0]['text']
    assert 'Harbor Gate' in prompt_text
    assert 'North Dock' in prompt_text
    assert 'Mira' in prompt_text
    assert 'Devon sits at the cafe.' in prompt_text
    assert turn_call['params']['model'] == 'claude-sonnet-4-6'
    assert turn_call['params']['effort'] == 'low'
    schema = turn_call['params']['outputSchema']
    assert schema['additionalProperties'] is False
    assert set(schema['required']) == set(schema['properties'].keys())
    assert any(c['method'] == 'thread/discard' for c in seen_calls)


def test_generate_craft_example_rejects_unknown_lane_and_incomplete_output(tmp_path: Path):
    from proseview.craft import generate_craft_example

    root = tmp_path / 'novel'
    (root / 'manuscript').mkdir(parents=True)
    with pytest.raises(ValueError, match='Unknown craft'):
        generate_craft_example(root, guide_id='craft_mckee', lane_id='does_not_exist')


def test_craft_example_prompt_prioritizes_clarity_and_skips_builtin_example_why():
    from proseview import craft

    guide = craft.craft_guide("craft_mckee")
    lane = craft.craft_focus("craft_mckee", "tactics")
    prompt = craft.build_craft_example_prompt(guide, lane, style="tension")
    # The built-in example's explanation names its own props; feeding it back made agents remix that scene.
    assert lane["why"] not in prompt
    assert lane["summary"] in prompt
    assert lane["working"] in prompt  # listed only as an example to avoid
    assert "Clarity comes first" in prompt
    assert "SAME moment" in prompt
    assert "no unexplained props" in prompt
