"""The formatting writer refuses stale content and non-formatting edits."""
import pytest

from proseview.wrapping import rewrap_markdown
from proseview.scenes import split_frontmatter, extract_scene_text


def test_wrapping_write_conflict_and_structure_guard(server):
    target = server.scene_path()
    raw = target.read_text()
    before = extract_scene_text(split_frontmatter(raw)[1])
    preview = server.post_json('/api/scene/wrapping/preview', {'content':before,'width':72})
    assert preview.status == 200
    after = preview.json()['content']
    payload = {'path':'ch01/01-opening.md','before':before,'content':after,'open_mtime':target.stat().st_mtime}
    bad = {**payload, 'content':after.replace('The loft', 'The room', 1)}
    assert server.post_json('/api/scene/wrapping/write', bad).status == 400
    assert target.read_text() == raw
    assert server.post_json('/api/scene/wrapping/write', {**payload,'open_mtime':1}).status == 409
    assert target.read_text() == raw
    assert server.post_json('/api/scene/wrapping/write', {**payload,'path':'../../../outside.md'}).status == 403
    response = server.post_json('/api/scene/wrapping/write', payload)
    assert response.status == 200, response.json()
    assert extract_scene_text(split_frontmatter(target.read_text())[1]) == after


@pytest.mark.parametrize('bom', ['', '\ufeff'])
def test_wrapping_preserves_crlf_and_a_missing_final_newline(server, bom):
    target = server.scene_path()
    raw = bom + '# Scene\r\n\r\n' + 'A long sentence with some words that should wrap safely. ' * 8
    target.write_bytes(raw.encode())
    before = extract_scene_text(split_frontmatter(raw.removeprefix('\ufeff'))[1])
    after = rewrap_markdown(before,72)['content']
    response = server.post_json('/api/scene/wrapping/write', {'path':'ch01/01-opening.md','before':before,'content':after,'open_mtime':target.stat().st_mtime})
    assert response.status == 200, response.json()
    out = target.read_bytes()
    assert out.startswith((bom + '# Scene\r\n\r\n').encode())
    assert not out.endswith(b'\n')
    assert b'\n' not in out.replace(b'\r\n', b'')


def test_wrapping_preserves_extra_trailing_blank_lines(server):
    target = server.scene_path()
    raw = '# Scene\n\n' + 'A long sentence with some words that should wrap safely. ' * 8 + '\n\n\n'
    target.write_text(raw)
    before = extract_scene_text(split_frontmatter(raw)[1])
    after = rewrap_markdown(before,72)['content']
    response = server.post_json('/api/scene/wrapping/write', {'path':'ch01/01-opening.md','before':before,'content':after,'open_mtime':target.stat().st_mtime})
    assert response.status == 200, response.json()
    assert target.read_text().endswith('\n\n\n')
