"""A batch can change only its scanned scenes and never discard later edits."""
import json
from pathlib import Path

import pytest

from proseview import bulk_wrapping as bulk
from proseview.config import Config
from proseview.wrapping import wrapping_equivalent

A = 'ch01/01-arrival.md'
B = 'ch02/01-return.md'
C = 'ch02/02-quiet.md'
PROSE = ('She kept the *folded letter* beside [the window](https://example.com/a_(b) "A title") '
         'and typed `do not split this code` before she turned toward the quiet hallway. ')


@pytest.fixture
def book(tmp_path):
    root = tmp_path / 'book'
    for rel, raw in [(A, '---\ntitle: Arrival\nchapter: 1\n---\n\n# Arrival\n\n' + PROSE + '\n\n<!-- NOTE: keep this -->\n'),
                     (B, '\ufeff---\ntitle: Return\nchapter: 2\n---\n\n# Return\n\n' + PROSE + '\n'),
                     (C, '# Quiet\n\nA short paragraph.\n')]:
        target = root / 'manuscript' / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw.replace('\n','\r\n').encode() if rel == B else raw.encode())
    return root


def read(root, rel):
    return (root / 'manuscript' / rel).read_bytes()


def scan(root, paths=None):
    return bulk.scan(root, Config(), paths or [A,B,C], 72)


def test_catalog_and_read_only_scan(book):
    hidden = book / 'manuscript/ch01/02-note.md'
    hidden.write_text('---\nscene: false\n---\n\n' + PROSE)
    before = {p: (read(book,p), (book/'manuscript'/p).stat().st_mtime_ns) for p in [A,B,C]}
    listing = bulk.catalog(book, Config())
    assert [s['path'] for s in listing['scenes']] == [A,B,C]
    assert listing['scenes'][0]['chapter_key'] == 'ch01'
    preview = scan(book)
    assert [f['status'] for f in preview['files']] == ['ready','ready','unchanged']
    assert '*folded letter*' in preview['files'][0]['paragraphs'][0]['after']
    assert '`do not split this code`' in preview['files'][0]['paragraphs'][0]['after']
    assert before == {p: (read(book,p), (book/'manuscript'/p).stat().st_mtime_ns) for p in [A,B,C]}


def test_selected_scenes_only_and_byte_exact_batch_undo(book):
    before = {p: read(book,p) for p in [A,B,C]}
    preview = scan(book)
    result = bulk.apply(book, Config(), preview['scan_id'], [A,B])
    assert len(result['changed']) == 2
    assert read(book,C) == before[C]
    for p in [A,B]:
        assert read(book,p) != before[p]
        assert wrapping_equivalent(before[p].decode(), read(book,p).decode())
    assert b'\n' not in read(book,B).replace(b'\r\n',b'')
    assert read(book,B).startswith(b'\xef\xbb\xbf')
    backups = [json.loads(p.read_text()) for p in (book/'.proseview/backups').rglob('*.json')]
    assert {p['content'] for p in backups} == {before[A].decode(),before[B].decode()}
    # Undo uses the durable receipt, independent of scan/process memory.
    bulk._SCANS.clear()
    receipt = bulk.catalog(book, Config())['last_batch']
    assert receipt['id'] == result['batch']['id']
    undone = bulk.undo(book, receipt['id'])
    assert len(undone['restored']) == 2
    assert undone['batch'] is None
    assert {p: read(book,p) for p in [A,B,C]} == before
    assert bulk.undo(book,receipt['id'])['restored'] == []


def test_unselected_scene_is_not_changed(book):
    before = read(book,B)
    result = bulk.apply(book,Config(),scan(book)['scan_id'],[A])
    assert [p['path'] for p in result['changed']] == [A]
    assert read(book,B) == before


def test_scan_conflict_skips_the_changed_file(book):
    preview = scan(book)
    newer = read(book,B) + b'New prose from another editor.'
    (book/'manuscript'/B).write_bytes(newer)
    result = bulk.apply(book,Config(),preview['scan_id'],[A,B])
    assert [p['path'] for p in result['changed']] == [A]
    assert [p['path'] for p in result['conflicts']] == [B]
    assert read(book,B) == newer
    assert result['batch']['paths'] == [A]


def test_undo_keeps_later_edits_and_can_retry_only_the_remaining_scene(book):
    original = {p: read(book,p) for p in [A,B]}
    result = bulk.apply(book,Config(),scan(book)['scan_id'],[A,B])
    wrapped = read(book,A)
    newer = wrapped + b'Newer words.'
    (book/'manuscript'/A).write_bytes(newer)
    undone = bulk.undo(book,result['batch']['id'])
    assert [p['path'] for p in undone['restored']] == [B]
    assert [p['path'] for p in undone['conflicts']] == [A]
    assert undone['batch']['paths'] == [A]
    assert read(book,A) == newer and read(book,B) == original[B]
    (book/'manuscript'/A).write_bytes(wrapped)
    assert [p['path'] for p in bulk.undo(book,result['batch']['id'])['restored']] == [A]
    assert read(book,A) == original[A]


@pytest.mark.parametrize('invalid', [['../outside.md'], [A,'missing.md'], [A,C]])
def test_invalid_apply_selection_fails_before_any_write(book, invalid):
    preview = scan(book)
    before = read(book,A)
    with pytest.raises(ValueError):
        bulk.apply(book,Config(),preview['scan_id'],invalid)
    assert read(book,A) == before


def test_scan_and_batch_ids_are_bound_to_book_root(book,tmp_path):
    preview = scan(book)
    with pytest.raises(ValueError):
        bulk.apply(tmp_path,Config(),preview['scan_id'],[A])
    result = bulk.apply(book,Config(),preview['scan_id'],[A])
    with pytest.raises(ValueError):
        bulk.undo(tmp_path,result['batch']['id'])
    with pytest.raises(ValueError):
        bulk.undo(book,'../../outside')
    with pytest.raises(ValueError):
        bulk.apply(book,Config(),preview['scan_id'],[A])


def test_symlink_swap_is_not_followed(book,tmp_path):
    preview = scan(book)
    outside = tmp_path/'outside.md'; outside.write_bytes(read(book,A))
    target = book/'manuscript'/A; target.unlink(); target.symlink_to(outside)
    result = bulk.apply(book,Config(),preview['scan_id'],[A])
    assert result['changed'] == [] and result['conflicts']
    assert outside.read_bytes() == target.read_bytes()
    assert target.is_symlink()


def test_write_failure_has_an_undo_for_successful_files(book,monkeypatch):
    preview = scan(book)
    before = {p:read(book,p) for p in [A,B]}
    original = bulk.atomic_write_text
    def fail_second(path,text):
        if path == book/'manuscript'/B:
            raise OSError('Disk error')
        original(path,text)
    monkeypatch.setattr(bulk,'atomic_write_text',fail_second)
    result = bulk.apply(book,Config(),preview['scan_id'],[A,B])
    assert [p['path'] for p in result['changed']] == [A]
    assert result['batch']['paths'] == [A]
    assert read(book,B) == before[B]
    bulk.undo(book,result['batch']['id'])
    assert read(book,A) == before[A]


def test_interrupted_batch_originals_are_durable_before_first_write(book,monkeypatch):
    preview = scan(book)
    before = {p:read(book,p) for p in [A,B]}
    original = bulk.atomic_write_text
    def interrupt_second(path,text):
        if path == book/'manuscript'/B:
            raise KeyboardInterrupt()
        original(path,text)
    monkeypatch.setattr(bulk,'atomic_write_text',interrupt_second)
    with pytest.raises(KeyboardInterrupt):
        bulk.apply(book,Config(),preview['scan_id'],[A,B])
    receipt = bulk.catalog(book,Config())['last_batch']
    assert receipt
    bulk.undo(book,receipt['id'])
    assert {p:read(book,p) for p in [A,B]} == before


def test_undo_writes_the_journal_once_and_resumes_after_stopping_partway(book, monkeypatch):
    before = {p: read(book, p) for p in [A, B]}
    batch = bulk.apply(book, Config(), scan(book)['scan_id'], [A, B])['batch']
    writes = []
    real_persist = bulk._persist
    monkeypatch.setattr(bulk, '_persist', lambda root, b: (writes.append(1), real_persist(root, b)))

    # Undo stops after restoring A and before writing the journal at all.
    real_write = bulk.atomic_write_text
    def write_then_crash(target, text):
        real_write(target, text)
        raise KeyboardInterrupt
    monkeypatch.setattr(bulk, 'atomic_write_text', write_then_crash)
    with pytest.raises(KeyboardInterrupt):
        bulk.undo(book, batch['id'])
    assert writes == []
    monkeypatch.setattr(bulk, 'atomic_write_text', real_write)

    result = bulk.undo(book, batch['id'])
    assert writes == [1]
    assert {r['path'] for r in result['restored']} == {B} and result['conflicts'] == []
    assert {p: read(book, p) for p in [A, B]} == before
