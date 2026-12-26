"""Data-loss paths, driven the way a writer reaches them."""
import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .test_browser_e2e import enter_edit_mode, open_scene

pytestmark = pytest.mark.e2e_browser


def test_first_words_in_an_empty_scene_keep_its_frontmatter(page, server):
    rel = 'ch01/90-empty.md'
    scene = server.root / 'manuscript' / rel
    head = '---\nwhere: The bar\ngoal: Leave\n---\n# Closing Time\n\n'
    scene.write_text(head, encoding='utf-8')
    # The running server lists the new file a moment after it appears.
    for _ in range(20):
        page.goto(server.base_url, wait_until='load')
        if page.evaluate('rel => paths.includes(rel)', rel):
            break
        page.wait_for_timeout(300)
    open_scene(page, server, rel)
    enter_edit_mode(page)
    page.locator('#sceneProseHost .ProseMirror').click()
    page.keyboard.type('She locked the door.')
    with page.expect_response('**/save-scene') as saved:
        page.keyboard.press('ControlOrMeta+s')
    assert saved.value.ok
    assert scene.read_text(encoding='utf-8') == head + 'She locked the door.\n'


@pytest.mark.parametrize('zoom', [1, 1.5, 0.8])
def test_plan_picker_opens_under_its_button_at_any_zoom(page, server, zoom):
    page.goto(f'{server.base_url}#/tab/plans', wait_until='load')
    page.wait_for_selector('#plansRoot .plan-toolbar', state='attached')
    page.evaluate("""zoom => {
        document.body.style.zoom = zoom;
        const b = document.createElement('button');
        b.id = 'pickOpener'; b.textContent = 'Move';
        b.style.cssText = 'position:fixed;top:60px;left:500px;z-index:99';
        document.body.appendChild(b);
        window.proseviewPlans.moveChat(b, {agent: 'codex', thread_id: 't', title: 'T'});
    }""", zoom)
    picker = page.locator('.plan-keep')
    expect(picker).to_be_visible()
    box, opener = picker.bounding_box(), page.locator('#pickOpener').bounding_box()
    assert abs(box['y'] - (opener['y'] + opener['height'] + 4)) < 3
    assert abs(box['x'] + box['width'] - (opener['x'] + opener['width'])) < 3
