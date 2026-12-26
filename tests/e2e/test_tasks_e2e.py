"""The Tasks tab: TODOs and notes in one list, laid out like Plans."""
import re

import pytest

pytest.importorskip('playwright.sync_api')
from playwright.sync_api import expect

from .conftest import ANNOTATED_SCENE_REL

pytestmark = pytest.mark.e2e_browser


def _open_tasks(page, server):
    page.goto(f"{server.base_url}#/tab/tasks", wait_until="load")
    page.wait_for_selector('#tasksList .task-row')
    return page.locator('#tasksList')


def test_search_and_filter_tasks(page, server):
    tasks = _open_tasks(page, server)
    # It says what a TODO is for, next to what a plan is for.
    expect(page.locator('.tasks-kinds')).to_contain_text('A quick reminder in one scene')
    expect(page.locator('.tasks-kinds')).to_contain_text('Bigger work across scenes or chapters')
    expect(tasks).to_contain_text('Tighten this opening beat')
    expect(tasks).to_contain_text('Patel should not know about the safe yet')
    # Each task names its chapter and scene by number.
    row = tasks.locator('.task-row').filter(has_text='Tighten this opening beat')
    expect(row.locator('.task-place')).to_have_text(re.compile(r'^Chapter 1 · Scene \d+$'))
    # The plan button shows without hovering.
    expect(row.get_by_role('button', name='Make a plan')).to_be_visible()
    # Nothing is edited or deleted from here.
    expect(tasks.get_by_role('button', name=re.compile('^(Edit|Delete)'))).to_have_count(0)

    pills = page.locator('#tasksFilters')
    pills.get_by_role('button', name=re.compile('^Notes')).click()
    expect(tasks).not_to_contain_text('Tighten this opening beat')
    expect(tasks).to_contain_text('Patel should not know')
    pills.get_by_role('button', name=re.compile('^Continuity')).click()
    expect(pills.get_by_role('button', name=re.compile('^Continuity'))).to_have_attribute('aria-pressed', 'true')
    pills.get_by_role('button', name=re.compile('^All')).click()

    page.locator('#tasksSearch').fill('opening beat')
    expect(tasks.locator('.task-row')).to_have_count(1)
    page.locator('#tasksSearch').fill('nothing like this')
    expect(tasks).to_contain_text('Nothing matches')
    tasks.get_by_role('button', name='Show all').click()
    expect(page.locator('#tasksSearch')).to_have_value('')
    expect(tasks).to_contain_text('Tighten this opening beat')


def test_a_task_opens_its_scene_at_that_line(page, server):
    tasks = _open_tasks(page, server)
    tasks.get_by_role('link', name='Tighten this opening beat').click()
    expect(page).to_have_url(re.compile(r"#/scene/"))
    page.wait_for_selector('#sceneProseHost .ProseMirror')
    expect(page.locator('#sceneProseHost .para-flash')).to_have_count(1)


def test_turn_a_todo_into_a_plan_and_undo(page, server):
    scene = server.root / 'manuscript' / ANNOTATED_SCENE_REL
    before = scene.read_text(encoding='utf-8')
    tasks = _open_tasks(page, server)
    row = tasks.locator('.task-row').filter(has_text='Tighten this opening beat')
    row.hover()
    row.get_by_role('button', name='Make a plan').click()

    done = tasks.locator('.task-row.is-converted')
    expect(done).to_contain_text('PL-1001 · Tighten this opening beat')
    expect(done.get_by_role('button', name='Undo')).to_be_focused()
    assert '<!-- TODO: Tighten this opening beat -->' not in scene.read_text(encoding='utf-8')
    plan = (server.root / 'plans' / 'PL-1001.md').read_text(encoding='utf-8')
    assert ANNOTATED_SCENE_REL in plan

    done.get_by_role('button', name='Undo').click()
    expect(tasks.locator('.task-row.is-converted')).to_have_count(0)
    expect(tasks.get_by_role('link', name='Tighten this opening beat')).to_be_visible()
    assert scene.read_text(encoding='utf-8') == before
    assert not (server.root / 'plans' / 'PL-1001.md').exists()


def test_a_todo_stays_when_the_plan_cannot_be_made(page, server):
    scene = server.root / 'manuscript' / ANNOTATED_SCENE_REL
    before = scene.read_text(encoding='utf-8')
    tasks = _open_tasks(page, server)
    # The scene changed on disk after the page read it.
    scene.write_text(before + '\nOne more line.\n', encoding='utf-8')
    row = tasks.locator('.task-row').filter(has_text='Tighten this opening beat')
    row.hover()
    row.get_by_role('button', name='Make a plan').click()
    expect(row.locator('.task-row-error')).to_contain_text('The TODO is still in the scene')
    assert '<!-- TODO: Tighten this opening beat -->' in scene.read_text(encoding='utf-8')
    assert not (server.root / 'plans').exists() or not list((server.root / 'plans').glob('PL-*.md'))


@pytest.fixture
def vault_server(tmp_path, agent_bin, fake_home):
    """A book whose chapter folders aren't named ch01, with a wrapped TODO."""
    from .conftest import _start_server, _stop_server, _close_open_pages
    root = tmp_path / "vault"
    (root / ".obsidian").mkdir(parents=True)
    (root / ".proseview.yaml").write_text("manuscript_path: .\n", encoding="utf-8")
    for folder, scenes in {"Chapter 1": ["arrival", "storm"], "Chapter 2": ["harbor"]}.items():
        for i, name in enumerate(scenes, 1):
            path = root / folder / f"{i:02d}-{name}.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            todo = ("<!-- TODO: check the harbor master's\n     name against chapter one -->\n\n"
                    if name == "harbor" else "- [ ] ask who rang the bell\n\n" if name == "storm" else "")
            path.write_text(f"---\ntitle: {name.title()}\n---\n\nThe {name} came.\n\n{todo}It passed.\n", encoding="utf-8")
    server = _start_server(root, agent_bin, fake_home)
    try:
        yield server
    finally:
        _close_open_pages()
        _stop_server(server)


def test_tasks_in_any_folder_names_and_a_wrapped_todo(page, vault_server):
    tasks = _open_tasks(page, vault_server)
    row = tasks.locator('.task-row').filter(has_text="check the harbor master's name")
    # The chapter's place in the book, not its folder name.
    expect(row.locator('.task-place')).to_have_text('Chapter 2 · Scene 1')
    # A TODO wrapped over two lines still turns into a plan.
    row.get_by_role('button', name='Make a plan').click()
    expect(row).to_have_class(re.compile(r'\bis-converted\b'))
    scene = vault_server.root / "Chapter 2" / "01-harbor.md"
    assert 'TODO' not in scene.read_text(encoding='utf-8')
    assert (vault_server.root / 'plans' / 'PL-1001.md').is_file()


def test_obsidian_checkbox_tasks_show_in_tasks_and_tick_on_make_a_plan(page, vault_server):
    tasks = _open_tasks(page, vault_server)
    row = tasks.locator('.task-row').filter(has_text="ask who rang the bell")
    expect(row.locator('.task-place')).to_have_text('Chapter 1 · Scene 2')
    row.get_by_role('button', name='Make a plan').click()
    expect(row).to_have_class(re.compile(r'\bis-converted\b'))
    scene = vault_server.root / "Chapter 1" / "02-storm.md"
    assert '- [x] ask who rang the bell (PL-1001)' in scene.read_text(encoding='utf-8')
