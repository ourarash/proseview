"""The batch endpoints keep exact originals across a server restart."""
from proseview.wrapping import wrapping_equivalent


def test_bulk_routes_and_restart_undo(server):
    path = server.scene_path()
    before = path.read_bytes()
    catalog = server.post_json('/api/scenes/wrapping/catalog',{}).json()
    assert catalog['ok'] and any(s['path']=='ch01/01-opening.md' for s in catalog['scenes'])
    scan = server.post_json('/api/scenes/wrapping/scan',{'paths':['ch01/01-opening.md'],'width':40}).json()
    assert scan['ok']
    denied = server.post_json('/api/scenes/wrapping/apply', {'scan_id':scan['scan_id'],'paths':['../outside.md']})
    assert denied.status == 400
    assert path.read_bytes() == before
    result = server.post_json('/api/scenes/wrapping/apply',{'scan_id':scan['scan_id'],'paths':['ch01/01-opening.md']}).json()
    assert result['ok'] and result['changed']
    assert wrapping_equivalent(before.decode(),path.read_bytes().decode())
    server.restart()
    resumed = server.post_json('/api/scenes/wrapping/catalog',{}).json()
    assert resumed['last_batch']['id'] == result['batch']['id']
    undone = server.post_json('/api/scenes/wrapping/undo',{'batch_id':resumed['last_batch']['id']}).json()
    assert undone['ok'] and undone['restored']
    assert path.read_bytes() == before
