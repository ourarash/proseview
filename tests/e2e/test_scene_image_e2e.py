"""End-to-end browser tests for Scene Image generation, preview, chat cards, and inline editor."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Browser, Locator, Page, expect  # noqa: E402

from .conftest import SCENE_REL, ProseviewServer  # noqa: E402

from proseview.scene_image import (  # noqa: E402
    insert_scene_image,
    save_chat_generated_image,
    save_scene_image_preview,
)

pytestmark = pytest.mark.e2e_browser

_SAMPLE_JPG = (
    Path(__file__).resolve().parents[2]
    / "proseview"
    / "templates"
    / "assets"
    / "scene-styles"
    / "ink_watercolor.jpg"
)
_SAMPLE_JPG_2 = (
    Path(__file__).resolve().parents[2]
    / "proseview"
    / "templates"
    / "assets"
    / "scene-styles"
    / "woodcut.jpg"
)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _start_server(root: Path) -> tuple[subprocess.Popen[str], str]:
    port = _free_port()
    # A home of its own: the real one's settings (a privacy cover that starts
    # shown, say) must not decide what this test sees.
    home = root.parent / f"{root.name}-home"
    home.mkdir(exist_ok=True)
    proc = subprocess.Popen(
        [sys.executable, "-m", "proseview", "serve", "--root", str(root), "--port", str(port), "--no-open"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env={**os.environ, "HOME": str(home)},
    )
    url = f"http://127.0.0.1:{port}/"
    for _ in range(80):
        if proc.poll() is not None:
            raise RuntimeError(f"proseview exited early: {proc.stdout.read() if proc.stdout else ''}")
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                if resp.status == 200:
                    return proc, url
        except Exception:
            time.sleep(0.15)
    proc.terminate()
    raise RuntimeError("proseview server did not become ready")


def _seed_book(tmp_path: Path) -> tuple[Path, Path]:
    (tmp_path / "proseview.yaml").write_text(
        "title: Scene Image E2E\nauthor: Test Author\nmanuscript: manuscript\n",
        encoding="utf-8",
    )
    ch = tmp_path / "manuscript" / "ch01"
    ch.mkdir(parents=True)
    scene = ch / "01-opening.md"
    scene.write_text(
        "---\ntitle: Opening at the Bar\nstatus: draft\n---\n\n"
        "The room smelled of rain and cedar.\n\n"
        "Nima looked up from his glass.\n",
        encoding="utf-8",
    )
    return tmp_path, scene


def _image_pixels(image: Locator) -> str:
    """Compare decoded thumbnails, rather than just a successful HTTP request."""
    return image.evaluate("""async img => {
        // Chat thumbnails load lazily, and decode() rejects before they have.
        if (!img.complete || !img.naturalWidth) {
            await new Promise(done => img.addEventListener('load', done, {once: true}));
        }
        await img.decode();
        const canvas = document.createElement('canvas');
        canvas.width = canvas.height = 16;
        canvas.getContext('2d').drawImage(img, 0, 0, 16, 16);
        return canvas.toDataURL();
    }""")


@pytest.mark.parametrize("source", ["chat", "preview"])
def test_insert_reloads_replaced_image_after_slow_scene_refresh(
    page: Page, server: ProseviewServer, source: str,
) -> None:
    old_bytes, new_bytes = _SAMPLE_JPG.read_bytes(), _SAMPLE_JPG_2.read_bytes()
    old = save_chat_generated_image(
        server.root, old_bytes, ".jpg", "image/jpeg",
        agent="codex", scene_path=SCENE_REL, alt="Scene illustration",
    )
    latest = save_chat_generated_image(
        server.root, new_bytes, ".jpg", "image/jpeg",
        agent="codex", scene_path=SCENE_REL, alt="Scene illustration",
    )
    inserted = insert_scene_image(server.root, SCENE_REL, chat_image_id=old["image_id"])
    original_markdown = server.scene_path().read_text(encoding="utf-8")
    if source == "preview":
        save_scene_image_preview(
            server.root, SCENE_REL, new_bytes, ".jpg", "image/jpeg",
            agent="codex", style_id="woodcut", alt="Scene illustration",
        )

    # The files changed behind a running server; load once it has noticed.
    for _ in range(20):
        page.goto(server.base_url, wait_until="load")
        if page.evaluate("([p, name]) => (contents[p] || '').includes(name)",
                         [SCENE_REL, Path(inserted["asset_repo_path"]).name]):
            break
        page.wait_for_timeout(300)
    page.goto(f"{server.base_url}#/scene/{SCENE_REL}", wait_until="load")
    image = page.locator("#sceneProseHost .pm-scene-image")
    expect(image).to_be_visible()
    original_pixels = _image_pixels(image)
    page.evaluate("""payload => {
        const host = document.createElement('div');
        host.id = 'testChatImage';
        host.style.cssText = 'position:fixed;bottom:0;right:0;width:300px;z-index:9999';
        document.body.appendChild(host);
        renderDiscussSceneImageCard(JSON.stringify(payload), host);
    }""", latest)
    expected_pixels = _image_pixels(page.locator("#testChatImage img"))
    assert expected_pixels != original_pixels
    page.wait_for_function("!_refreshInFlight && !_refreshTimer")
    page.evaluate("window.beforeInsertView = _pmView")

    # Keep the scene redraw pending beyond the old 250 ms cache-busting timer.
    pending = []
    page.route("**/scene-data?*", lambda route: pending.append(route))
    button = (page.locator("#testChatImage").get_by_role("button", name="Insert into scene", exact=True)
              if source == "chat" else page.locator("#sceneImageInsertBtn"))
    with page.expect_response("**/api/scene/image/insert") as response:
        button.click()
    assert response.value.ok
    assert (server.root / inserted["asset_repo_path"]).read_bytes() == new_bytes
    # The filename, alt text, and Markdown stay identical while the pixels change.
    assert server.scene_path().read_text(encoding="utf-8") == original_markdown
    page.wait_for_timeout(400)
    assert pending, "Insert should request a scene refresh"
    assert _image_pixels(image) == expected_pixels
    page.unroute("**/scene-data?*")
    for route in pending:
        route.continue_()
    page.wait_for_function("!_refreshInFlight && _pmView !== window.beforeInsertView")
    expect(image).to_have_attribute("src", re.compile(r"\?v=.+"))
    assert _image_pixels(image) == expected_pixels

    # Leaving and reopening the scene must keep the new bitmap too.
    page.evaluate("scene => openSceneModal(paths.find(path => path !== scene))", SCENE_REL)
    page.evaluate("scene => openSceneModal(scene)", SCENE_REL)
    expect(image).to_have_attribute("src", re.compile(r"\?v=.+"))
    assert _image_pixels(image) == expected_pixels

    # Inserting an earlier chat image still uses that selected version.
    latest_src = image.get_attribute("src")
    page.evaluate("""payload => {
        const host = document.getElementById('testChatImage');
        host.replaceChildren();
        renderDiscussSceneImageCard(JSON.stringify(payload), host);
    }""", old)
    with page.expect_response("**/api/scene/image/insert") as response:
        page.locator("#testChatImage").get_by_role("button", name="Insert into scene", exact=True).click()
    assert response.value.ok
    expect(image).not_to_have_attribute("src", latest_src)
    assert _image_pixels(image) == original_pixels
    assert (server.root / inserted["asset_repo_path"]).read_bytes() == old_bytes


def test_scene_image_preview_switcher_insert_and_inline_editor(browser: Browser, tmp_path: Path) -> None:
    root, scene = _seed_book(tmp_path)
    rel = "ch01/01-opening.md"
    sample1 = _SAMPLE_JPG.read_bytes()
    sample2 = _SAMPLE_JPG_2.read_bytes()

    # Seed two preview takes (as produced by Codex or Agy)
    save_scene_image_preview(
        root, rel, sample1, ".jpg", "image/jpeg",
        agent="codex", style_id="ink_watercolor", style_name="Ink & Watercolor",
        alt="Amber bar at dusk",
    )
    save_scene_image_preview(
        root, rel, sample2, ".jpg", "image/jpeg",
        agent="agy", style_id="woodcut", style_name="Woodcut & Engraving",
        alt="Monochrome woodcut bar",
    )
    chat_meta = save_chat_generated_image(
        root, sample2, ".jpg", "image/jpeg",
        agent="agy", scene_path=rel, alt="Monochrome woodcut bar",
    )

    proc, url = _start_server(root)
    errors: list[str] = []
    try:
        page: Page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(8000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        # This home has no signed-in agent, so asking for models may answer 401.
        # Inserting a take deletes its preview, which a redraw may still request.
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error"
                and not re.search("/api/discuss/models|/api/scene/image/preview",
                                  (msg.location or {}).get("url", "")) else None)

        page.goto(url + f"#/scene/{rel}", wait_until="load")
        page.wait_for_selector(".scene-image-preview-card", state="visible")

        # 1. Preview host aligns with the reading column (never stretches full-bleed)
        widths = page.evaluate("""() => {
            const fm = document.getElementById('sceneFrontmatter').getBoundingClientRect();
            const si = document.getElementById('sceneImageHost').getBoundingClientRect();
            return {fmLeft: Math.round(fm.left), siLeft: Math.round(si.left), fmWidth: Math.round(fm.width), siWidth: Math.round(si.width)};
        }""")
        assert widths["siLeft"] == widths["fmLeft"]
        assert widths["siWidth"] == widths["fmWidth"]

        # 2. Take switcher cycles 2 / 2 -> 1 / 2
        assert page.locator(".scene-image-take-count").inner_text().strip() == "2 / 2"
        page.locator("#sceneImagePrevTake").click()
        page.wait_for_function("() => document.querySelector('.scene-image-take-count')?.textContent?.trim() === '1 / 2'")

        # 3. Discuss chat card renderer displays a real loaded image + actions
        card_ok = page.evaluate("""(payload) => {
            const host = document.createElement('div');
            document.body.appendChild(host);
            window.renderDiscussSceneImageCard(JSON.stringify(payload), host);
            const img = host.querySelector('img.discuss-scene-image-thumb');
            const btns = Array.from(host.querySelectorAll('button')).map(b => b.textContent.trim());
            const src = img ? img.getAttribute('src') : '';
            host.remove();
            return {src, btns};
        }""", chat_meta)
        assert card_ok["src"] == chat_meta["url"]
        assert "Use as preview" in card_ok["btns"] and "Insert into scene" in card_ok["btns"]

        # 4. Insert Take 1 -> saves under chapter assets/ as HTML <img width="600">
        page.locator("#sceneImageInsertBtn").click()
        page.wait_for_selector("#sceneProseHost .pm-scene-image", state="visible")
        saved_md = scene.read_text(encoding="utf-8")
        assert '<img src="assets/01-opening.jpg" alt="Amber bar at dusk" width="600">' in saved_md
        assert (root / "manuscript" / "ch01" / "assets" / "01-opening.jpg").is_file()
        # The relative src still loads in the dashboard.
        page.wait_for_function(
            "() => { const i = document.querySelector('#sceneProseHost .pm-scene-image');"
            " return i && i.complete && i.naturalWidth > 0 && i.getAttribute('src').startsWith('/repo-asset/'); }"
        )

        # 5. Hover Edit -> opens calm IMAGE editor (never yellow NOTE), updates width to 500, toggles </> HTML
        page.locator("#sceneProseHost .pm-scene-image").hover()
        page.locator(".pm-scene-image-action", has_text="Edit").click()
        page.wait_for_selector(".pm-image-editor", state="visible")
        assert page.locator(".pm-image-editor-badge").inner_text().strip().lower() == "image"
        page.locator(".pm-image-editor-preset", has_text="500").click()
        page.locator(".pm-image-editor-mode-btn").click()
        assert 'width="500"' in page.locator(".pm-image-editor-raw").input_value()
        page.locator(".pm-image-editor .pm-annotation-save").click()
        page.wait_for_selector(".pm-image-editor", state="hidden")
        # The save lands a moment after the editor closes.
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and 'width="500"' not in scene.read_text(encoding="utf-8"):
            time.sleep(0.1)
        assert 'width="500"' in scene.read_text(encoding="utf-8")

        # 6. Hover Remove deletes the embedded image cleanly and auto-saves
        page.locator("#sceneProseHost .pm-scene-image").hover()
        page.locator(".pm-scene-image-action", has_text="Remove").click()
        page.wait_for_function("() => !document.querySelector('#sceneProseHost .pm-scene-image')")
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and "<img" in scene.read_text(encoding="utf-8"):
            time.sleep(0.1)
        assert "<img" not in scene.read_text(encoding="utf-8")
        assert errors == []
        page.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()


def test_the_image_button_opens_its_options_before_any_agent_runs(page: Page, server: ProseviewServer) -> None:
    """One click shows the style, agent and direction; only Create
    illustration starts a job, and Esc backs out to the button."""
    from .test_browser_e2e import open_scene

    started: list[str] = []
    page.on("request", lambda r: "/api/scene/image/generate" in r.url and started.append(r.url))
    open_scene(page, server)
    button = page.locator("#sceneImageBtn")
    button.click()
    menu = page.locator("#sceneImageMenu")
    expect(menu).to_be_visible()
    expect(menu.get_by_role("button", name="Create illustration")).to_be_visible()
    page.wait_for_timeout(300)
    assert started == []
    page.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    assert page.evaluate("document.activeElement.id") == "sceneImageBtn"
    assert started == []
