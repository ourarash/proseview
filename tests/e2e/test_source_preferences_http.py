"""Book source preferences survive process restarts and simultaneous changes."""
from concurrent.futures import ThreadPoolExecutor
import json
import urllib.error
import urllib.request

from proseview.config import Config


def _patch(server, payload):
    request = urllib.request.Request(server.url('/api/settings'), method='PATCH', data=json.dumps(payload).encode(), headers={
        'Content-Type':'application/json', 'X-Proseview-Session':server.session_token,
    })
    try:
        with urllib.request.urlopen(request,timeout=10) as response:
            return response.status,json.load(response)
    except urllib.error.HTTPError as error:
        return error.code,json.load(error)


def test_source_preferences_merge_concurrent_changes_and_survive_restart(server):
    patches = [{'source_line_numbers':False}, {'source_line_number_style':'first'}, {'source_line_breaks':True}, {'wrap_width':72}]
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda patch:_patch(server,patch),patches))
    assert all(status == 200 and body['ok'] and body['source_settings'] for status,body in responses)
    server.restart()
    cfg = Config.load(server.root)
    assert cfg.source_line_numbers is False
    assert cfg.source_line_number_style == 'first'
    assert cfg.source_line_breaks is True
    assert cfg.wrap_width == 72
    for payload in [{'source_line_breaks':'true'}, {'source_line_numbers':None}, {'source_line_number_style':'other'}]:
        status,body = _patch(server,payload)
        assert status == 400
        assert body['ok'] is False
    assert Config.load(server.root) == cfg
