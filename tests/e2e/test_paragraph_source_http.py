"""The source writer accepts one verified span and rejects stale revisions."""
import pytest

from proseview.scenes import extract_scene_text, split_frontmatter

P = 'The *same* paragraph with a [link][ref].'


@pytest.mark.parametrize('newline',['\n','\r\n'])
def test_paragraph_source_writer_splices_only_the_named_span(server,newline):
    raw = '\ufeff---\ntitle: Source\n---\n\n# Source\n\n'+P+'\n\n<!-- NOTE: keep -->\n\n'+P+'\n\n[ref]: example.md\n'
    target = server.scene_path(); target.write_bytes(raw.replace('\n',newline).encode())
    before = extract_scene_text(split_frontmatter(raw.removeprefix('\ufeff'))[1])
    text = 'Changed **words**\nand manual line wrapping.'
    response = server.post_json('/api/scene/paragraph/write',{'path':'ch01/01-opening.md','scene_before':before,
        'line':5,'paragraph_before':P,'replacement':text,'open_mtime':target.stat().st_mtime})
    assert response.status == 200,response.json()
    assert target.read_bytes() == (raw.rsplit(P,1)[0]+text+raw.rsplit(P,1)[1]).replace('\n',newline).encode()


def test_source_writer_refuses_structural_or_stale_edits(server):
    target = server.scene_path()
    raw = '# Source\n\n'+P+'\n\n'+P+'\n'
    target.write_text(raw)
    before = extract_scene_text(split_frontmatter(raw)[1])
    payload = {'path':'ch01/01-opening.md','scene_before':before,'line':1,'paragraph_before':P,'replacement':'# Heading',
               'open_mtime':target.stat().st_mtime}
    assert server.post_json('/api/scene/paragraph/write',payload).status == 400
    assert target.read_text() == raw
    payload.update(replacement='Changed words.',open_mtime=1)
    assert server.post_json('/api/scene/paragraph/write',payload).status == 409
    payload.update(open_mtime=target.stat().st_mtime,scene_before=before+' changed')
    assert server.post_json('/api/scene/paragraph/write',payload).status == 409
    assert target.read_text() == raw
