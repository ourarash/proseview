"""Browser E2E tests for the Reading Room tab, craft lenses, themes, and phone layout."""

from __future__ import annotations

import base64
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api", reason="pip install -e '.[e2e]'")

from playwright.sync_api import Browser, Page  # noqa: E2E / pytest

from .conftest import ProseviewServer

pytestmark = pytest.mark.e2e_browser


def _state_dir_for(server: ProseviewServer) -> Path:
    xdg = server.env.get("XDG_STATE_HOME")
    if xdg:
        return Path(xdg).expanduser() / "proseview" / "reading-room"
    if sys.platform == "darwin":
        return Path(server.home) / "Library" / "Application Support" / "Proseview" / "reading-room"
    return Path(server.home) / ".local" / "state" / "proseview" / "reading-room"


def _seed_issue(server: ProseviewServer) -> Path:
    store_dir = _state_dir_for(server)
    today_date = datetime.now().astimezone().date()
    today = today_date.isoformat()
    yesterday = (today_date - timedelta(days=1)).isoformat()
    issue_path = store_dir / "issues" / f"{today}.json"
    issue_path.parent.mkdir(parents=True, exist_ok=True)
    (store_dir / "images").mkdir(parents=True, exist_ok=True)
    (store_dir / "images" / "deadbeef12345678abcd1234.png").write_bytes(
        base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
    )
    issue = {
        "date": today,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "mode": "curator",
        "sources_ok": 11,
        "sources_total": 11,
        "feed_errors": {},
        "lead": {
            "id": "rr:lead",
            "source_id": "guardian_books",
            "source": "The Guardian Books",
            "monogram": "GB",
            "kind": "essay",
            "url": "https://example.com/anne-carson",
            "title": "Anne Carson's Quiet Architecture",
            "author": "A. Critic",
            "summary": "A sharp portrait of how verse and essay work together on the page.",
            "image": "",
            "cached_image": "deadbeef12345678abcd1234.png",
            "published_at": datetime.now(timezone.utc).isoformat(),
            "subscriber": False,
            "ai_publishing": False,
            "reason": "Connects structural restraint with emotional punch.",
            "also_in": [{"id": "rr:alt", "source": "Literary Hub", "url": "https://example.com/lh-alt", "title": "Carson profile"}],
        },
        "picks": [
            {
                "id": "rr:p1",
                "source_id": "publishers_weekly",
                "source": "Publishers Weekly",
                "monogram": "PW",
                "kind": "business",
                "url": "https://example.com/pw-deal",
                "title": "Small Presses Expand Translation Imprints",
                "author": "",
                "summary": "Independent houses are adding bilingual editors despite flat retail numbers.",
                "image": "",
                "published_at": datetime.now(timezone.utc).isoformat(),
                "subscriber": True,
                "ai_publishing": False,
                "reason": "Rarely covered bright spot in translated fiction.",
                "also_in": [],
            },
            {
                "id": "rr:p2",
                "source_id": "writer_beware",
                "source": "Writer Beware",
                "monogram": "WB",
                "kind": "business",
                "url": "https://example.com/ai-contract",
                "title": "Publishers Tighten AI Clauses in Standard Contracts",
                "author": "",
                "summary": "Updated agreements explicitly bar training data use across imprints.",
                "image": "",
                "published_at": datetime.now(timezone.utc).isoformat(),
                "subscriber": False,
                "ai_publishing": True,
                "reason": "Concrete contract language authors can ask about.",
                "also_in": [],
            },
        ],
        "rejected": [
            {
                "id": "rr:rej1",
                "source_id": "publishers_weekly",
                "source": "Publishers Weekly",
                "title": "Ten Bestsellers You Missed This Fall",
                "url": "https://example.com/listicle",
                "code": "roundup",
            },
        ],
        "not_selected": [
            {
                "id": "rr:ns1",
                "source_id": "lithub",
                "source": "Literary Hub",
                "title": "On Quiet Paragraphs in Winter Fiction",
                "url": "https://example.com/quiet-paragraphs",
                "kind": "essay",
                "score": 1.35,
            },
        ],
        "craft_technique": {"guide_id": "craft_mckee", "lane_id": "want"},
        "writer": {
            "title": "Octavia_E._Butler",
            "name": "Octavia E. Butler",
            "description": "American science fiction author",
            "facts": [
                {"label": "At the desk", "text": "She kept handwritten notes and woke before dawn to write."}
            ],
            "page_url": "https://en.wikipedia.org/wiki/Octavia_E._Butler",
            "image": None,
        },
        "quote": {
            "text": "Positive obsession is about not being able to stop yourself from finishing a book.",
            "source": "Bloodchild and Other Stories",
            "url": "https://en.wikiquote.org/wiki/Octavia_E._Butler",
        },
        "on_this_day": [
            {
                "year": 1847,
                "kind": "event",
                "text": "Emily Bronte published Wuthering Heights.",
                "url": "https://en.wikipedia.org/wiki/Wuthering_Heights",
                "cached_image": "deadbeef12345678abcd1234.png",
            },
            {
                "year": 1931,
                "kind": "birth",
                "text": "Jon Elia, Pakistani poet.",
                "url": "https://en.wikipedia.org/wiki/Jaun_Elia",
            },
        ],
        "literary_agents": {
            "handles": ["litagent.bsky.social"],
            "posts": [
                {
                    "id": "bsky:1",
                    "handle": "litagent.bsky.social",
                    "author": "@litagent.bsky.social",
                    "text": "Always thrilled to see grounded voice-driven literary fiction in the inbox.",
                    "url": "https://bsky.app/profile/litagent.bsky.social/post/1",
                    "published_at": datetime.now(timezone.utc).isoformat(),
                    "repost": False,
                }
            ],
            "deal": {
                "id": "rr:deal1",
                "source_id": "publishers_weekly",
                "source": "Publishers Weekly",
                "monogram": "PW",
                "kind": "business",
                "url": "https://example.com/deals/six-fig",
                "title": "Six-Figure Deal for Debut Collection",
                "author": "",
                "summary": "World rights sold at auction.",
                "published_at": datetime.now(timezone.utc).isoformat(),
                "subscriber": False,
                "ai_publishing": False,
            },
            "errors": {},
        },
    }
    issue_path.write_text(json.dumps(issue), encoding="utf-8")
    yesterday_issue = {
        "date": yesterday,
        "built_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        "mode": "rules",
        "sources_ok": 10,
        "sources_total": 11,
        "feed_errors": {},
        "lead": {
            "id": "rr:yday-lead",
            "source_id": "lithub",
            "source": "Literary Hub",
            "monogram": "LH",
            "kind": "essay",
            "url": "https://example.com/yesterday-essay",
            "title": "Yesterday's Quiet Craft Lead",
            "author": "B. Essayist",
            "summary": "Archived issue essay from yesterday.",
            "published_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
            "subscriber": False,
            "ai_publishing": False,
            "reason": "",
            "also_in": [],
        },
        "picks": [],
        "craft_technique": {"guide_id": "craft_mckee", "lane_id": "want"},
        "writer": None,
        "quote": None,
        "on_this_day": [],
    }
    (store_dir / "issues" / f"{yesterday}.json").write_text(json.dumps(yesterday_issue), encoding="utf-8")
    (store_dir / "feeds.json").write_text(
        json.dumps({"last_build_at": datetime.now(timezone.utc).isoformat()}),
        encoding="utf-8",
    )
    return issue_path


def test_reading_room_tab_lazy_load_craft_discuss_theme_and_phone_layout(
    browser: Browser,
    server: ProseviewServer,
) -> None:
    _seed_issue(server)

    context = browser.new_context(viewport={"width": 1280, "height": 860})
    page: Page = context.new_page()
    seen_rr_requests: list[str] = []
    page.on("request", lambda req: seen_rr_requests.append(req.url) if "/api/reading-room" in req.url else None)

    page.goto(server.base_url, wait_until="load")
    page.wait_for_selector("#sceneTable tbody tr")

    # Overview stays about the book (no writer card, no eager Reading Room fetches).
    assert page.locator("#reentryWriter").count() == 0
    assert seen_rr_requests == []

    # Open the Reading Room tab and verify cards + monogram + companion blocks.
    page.locator("#navReadingRoomTab").click()
    page.wait_for_selector(".rr-lead-title")
    assert any("/api/reading-room/issue" in u for u in seen_rr_requests)
    assert "Anne Carson" in page.locator(".rr-lead-title").inner_text()
    assert page.locator(".rr-sub-badge").text_content() == "Subscriber"
    assert page.locator(".rr-ai-badge").text_content() == "AI & publishing"
    assert "Literary Hub" in page.locator(".rr-also-in").inner_text()
    assert page.locator(".rr-writer-quote-card .rr-quote-text").inner_text().startswith("“Positive obsession")
    assert "curated by" in page.locator(".rr-masthead-status").inner_text().lower()
    assert page.locator(".rr-unread-dot").count() == 0
    assert "Refresh in " in page.locator(".rr-refresh-btn").inner_text()
    # Expand compact "Why it works & examples from famous books" disclosure before asserting inner quotes.
    page.locator(".rr-craft-more-summary").click()
    assert page.locator(".rr-craft-card .rr-quote-block").count() >= 2
    assert "Octavia E. Butler" in page.locator(".rr-writer-quote-card").inner_text()
    assert "1847" in page.locator(".rr-otd-card").inner_text()
    otd_text = page.locator(".rr-otd-card").inner_text().lower()
    assert "event" in otd_text and "born" in otd_text
    otd_img_src = page.locator(".rr-otd-card img.rr-otd-thumb").first.get_attribute("src") or ""
    assert "/api/reading-room/image?file=deadbeef12345678abcd1234.png" in otd_img_src
    assert page.locator(".rr-otd-card .rr-otd-monogram").count() == 1
    assert "litagent.bsky.social" in page.locator(".rr-agents-card").inner_text()
    assert "Six-Figure Deal" in page.locator(".rr-agents-card").inner_text()
    lead_img_src = page.locator(".rr-lead-card img.rr-thumb").get_attribute("src") or ""
    assert "/api/reading-room/image?file=deadbeef12345678abcd1234.png" in lead_img_src
    craft_text = page.locator(".rr-craft-card").inner_text()
    assert "from famous books" in craft_text.lower()
    assert "The Great Gatsby" in craft_text
    assert "Chapter V — Waiting for Daisy at Nick’s cottage" in craft_text
    assert "How it uses the technique:" in craft_text
    quote_text = page.locator(".rr-craft-card .rr-famous-quote").first.inner_text().strip()
    assert quote_text.startswith("“") and quote_text.endswith("”")
    link = page.locator(".rr-craft-card .rr-famous-link").first
    assert "Read complete passage" in link.inner_text()
    assert "standardebooks.org/" in (link.get_attribute("href") or "")
    # Magazine layout places side column beside main column, and buttons remain compact (< 25).
    assert page.locator(".rr-magazine-layout .rr-main-col").count() == 1
    assert page.locator(".rr-magazine-layout .rr-side-col").count() == 1
    assert page.locator("#readingRoomContent .rr-action-btn").count() <= 10
    assert page.locator("#readingRoomContent button:visible").count() <= 25

    # Check 1024px toolbar layout has zero overlap and lead card stacks image above text.
    page.set_viewport_size({"width": 1024, "height": 768})
    layout_1024 = page.evaluate("""() => {
        const rr = document.getElementById('navReadingRoomTab')?.getBoundingClientRect();
        const fl = document.getElementById('sidebarOpenBtn')?.getBoundingClientRect();
        const img = document.querySelector('.rr-lead-card .rr-media')?.getBoundingClientRect();
        const body = document.querySelector('.rr-lead-card .rr-card-body')?.getBoundingClientRect();
        const overlap = (!rr || !fl) ? true : !(rr.right <= fl.left || rr.left >= fl.right || rr.bottom <= fl.top || rr.top >= fl.bottom);
        const stacked = !!img && !!body && img.bottom <= body.top + 2;
        return { overlap, stacked };
    }""")
    assert layout_1024["overlap"] is False
    assert layout_1024["stacked"] is True
    page.set_viewport_size({"width": 1280, "height": 860})

    # Past issues strip switches to yesterday's issue without starting a build, and Today switches back.
    assert page.locator(".rr-past-pill").count() >= 2
    page.locator(".rr-past-pill").nth(1).click()
    page.wait_for_selector(".rr-lead-title:has-text(\"Yesterday's Quiet Craft Lead\")")
    assert "past issue" in page.locator(".rr-masthead-kicker").inner_text().lower()
    page.locator(".rr-today-btn").click()
    page.wait_for_selector(".rr-lead-title:has-text(\"Anne Carson's Quiet Architecture\")")

    # Clicking "↻ Another" cycles the craft technique locally with zero network requests.
    req_count_before = len(seen_rr_requests)
    first_craft = page.locator(".rr-craft-card .rr-companion-title").inner_text()
    page.locator(".rr-another-btn").click()
    second_craft = page.locator(".rr-craft-card .rr-companion-title").inner_text()
    assert second_craft != first_craft
    assert len(seen_rr_requests) == req_count_before

    # "Try on my last scene" opens #discussPanel anchored to the hero scene with craft prompt.
    page.locator(".rr-try-scene-btn").click()
    page.wait_for_selector("#discussPanel:not([hidden])")
    val = page.locator("#discussInput").input_value()
    assert "Craft technique:" in val
    page.locator("#discussPanel [aria-label='Close discussion'], #discussClose").first.click() if page.locator("#discussClose").count() else None

    # Split scene picker menu lets the author filter & pick another scene locally with Enter.
    req_before_picker = len(seen_rr_requests)
    page.locator(".rr-scene-picker-toggle").click()
    page.wait_for_selector(".rr-scene-menu:not([hidden])")
    assert page.locator(".rr-scene-option").count() >= 2
    second_opt = page.locator(".rr-scene-option").nth(1)
    second_scene_path = second_opt.get_attribute("data-scene-path") or ""
    second_scene_label = (second_opt.inner_text() or "").strip()
    page.locator(".rr-scene-filter").fill(second_scene_path)
    page.locator(".rr-scene-filter").press("Enter")
    page.wait_for_selector("#discussPanel:not([hidden])")
    assert second_scene_path in (page.locator("#discussPanel").get_attribute("data-doc-key") or "") or second_scene_label in (page.locator("#discussPanel").inner_text() or "")
    assert len(seen_rr_requests) == req_before_picker
    page.locator("#discussPanel [aria-label='Close discussion'], #discussClose").first.click() if page.locator("#discussClose").count() else None

    # Masthead "Why not?" opens the cut + near-miss dialog when mode === 'curator'.
    page.locator(".rr-whynot-btn").click()
    page.wait_for_selector("#rrWhyNotDialog[open]")
    whynot_text = page.locator("#rrWhyNotDialog").inner_text()
    assert "Cut" in whynot_text
    assert "Good, but not in today’s issue" in whynot_text
    assert page.locator("#rrWhyNotDialog .rr-whynot-settings-btn").count() == 1
    assert "Ten Bestsellers You Missed This Fall" in whynot_text
    assert "On Quiet Paragraphs in Winter Fiction" in whynot_text
    page.locator("#rrWhyNotClose").click()
    page.wait_for_timeout(50)
    assert not page.locator("#rrWhyNotDialog").evaluate("el => el.open")

    # Settings modal uses dedicated Reading Room tab, stays bounded within 85vh, and scrolls internally.
    page.set_viewport_size({"width": 1024, "height": 768})
    page.locator("#settingsOpenBtn").click()
    page.wait_for_selector("#settingsDialog[open]")
    dlg_metrics = page.evaluate("""() => {
        const dlg = document.getElementById('settingsDialog');
        const body = dlg.querySelector('.settings-body');
        return {
            h: dlg.getBoundingClientRect().height,
            vh: window.innerHeight,
            overscroll: getComputedStyle(body).overscrollBehaviorY,
        };
    }""")
    assert dlg_metrics["h"] <= dlg_metrics["vh"] * 0.86
    assert dlg_metrics["overscroll"] == "contain"
    page.locator("#settingsTabReadingroom").click()
    page.locator("#settingsReadingRoomAgents").fill("127.0.0.1")
    page.locator("#settingsReadingRoomAgentsSave").click()
    page.wait_for_function("() => (document.querySelector('#settingsReadingRoomAgentsStatus')?.textContent || '').includes('IP addresses')")
    page.locator("#settingsReadingRoomAgents").fill("@freshagent.bsky.social, second.example.com")
    page.locator("#settingsReadingRoomAgentsSave").click()
    page.wait_for_function("() => (document.querySelector('#settingsReadingRoomAgentsStatus')?.textContent || '').includes('Saved (2 handles)')")
    assert page.locator("#settingsReadingRoomAgentsChips .settings-rr-chip").count() == 2
    assert page.locator(".settings-rr-source-group").count() >= 3
    assert page.locator("#settingsReadingRoomSources input[type='checkbox']").count() >= 10
    sources_scroll = page.evaluate("""() => {
        const el = document.getElementById('settingsReadingRoomSources');
        if (!el) return null;
        const cs = getComputedStyle(el);
        return { overflowY: cs.overflowY, scrollH: el.scrollHeight, clientH: el.clientHeight };
    }""")
    assert sources_scroll is not None
    assert sources_scroll["overflowY"] not in ("auto", "scroll")
    assert sources_scroll["scrollH"] <= sources_scroll["clientH"] + 2
    assert page.locator("#settingsReadingRoomForums").count() == 1
    assert page.locator("#settingsReadingRoomCurator").count() == 1
    assert page.locator("#settingsReadingRoomCurator").input_value() == "auto"
    assert page.locator("#settingsReadingRoomCuratorModel").count() == 1
    page.locator("#settingsReadingRoomCurator").select_option("off")
    page.wait_for_function("() => (document.querySelector('#settingsReadingRoomCuratorStatus')?.textContent || '').includes('rules only')")
    page.locator("#settingsReadingRoomCurator").select_option("auto")
    page.locator("#settingsReadingRoomCuratorModel").fill("claude-sonnet-4-5")
    page.locator("#settingsReadingRoomCuratorModelSave").click()
    page.wait_for_function("() => (document.querySelector('#settingsReadingRoomCuratorStatus')?.textContent || '').includes('claude-sonnet-4-5')")
    page.locator("label:has(#settingsReadingRoomForums)").click()
    # Removing chips via × updates saved handles cleanly.
    page.locator("#settingsReadingRoomAgentsChips .settings-rr-chip-rm").first.click()
    page.wait_for_function("() => (document.querySelector('#settingsReadingRoomAgentsStatus')?.textContent || '').includes('Saved (1 handles)')")
    page.locator("#settingsReadingRoomAgentsChips .settings-rr-chip-rm").first.click()
    page.wait_for_function("() => (document.querySelector('#settingsReadingRoomAgentsStatus')?.textContent || '').includes('Saved (0 handles)')")
    page.locator("#settingsDialog [aria-label='Close settings']").click()
    page.set_viewport_size({"width": 1280, "height": 860})
    page.wait_for_selector(".rr-forums-card")
    assert "r/writing" in page.locator(".rr-forums-card").inner_text()
    # When handles & posts are both empty but a deal is present, the Bluesky hint still appears.
    def _no_posts_with_deal(route):
        resp = route.fetch()
        payload = json.loads(resp.text())
        if isinstance(payload.get("issue"), dict):
            payload["issue"]["literary_agents"] = {
                "handles": [],
                "posts": [],
                "deal": {"title": "Indie Deal", "source": "Publishers Weekly", "url": "https://example.com/deal"},
            }
        route.fulfill(response=resp, body=json.dumps(payload), headers={**resp.headers, "content-type": "application/json"})
    page.route("**/api/reading-room/issue*", _no_posts_with_deal)
    page.locator(".rr-past-pill").first.click()
    page.wait_for_function("() => (document.querySelector('.rr-agents-card')?.innerText || '').includes('Indie Deal')")
    agents_empty_text = page.locator(".rr-agents-card").inner_text()
    assert "Follow literary agents on Bluesky" in agents_empty_text
    assert "Indie Deal" in agents_empty_text
    page.unroute("**/api/reading-room/issue*", _no_posts_with_deal)
    page.wait_for_timeout(50)

    # Phase 4: Subscriber pick has NO "Read here" button; open-access lead opens In-app Reader modal.
    sub_pick = page.locator(".rr-pick-card:has-text('Small Presses Expand')")
    assert sub_pick.locator(".rr-read-btn").count() == 0
    seen_article_methods: list[str] = []

    def _fulfill_article(route):
        seen_article_methods.append(route.request.method)
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "ok": True,
                "id": "rr:lead",
                "title": "Anne Carson's Quiet Architecture",
                "source": "The Guardian Books",
                "url": "https://example.com/anne-carson",
                "paragraphs": [
                    "First reader paragraph extracted cleanly without scripts or banners.",
                    "Second reader paragraph illustrating structural restraint.",
                ],
            }),
        )

    page.route("**/api/reading-room/article*", _fulfill_article)
    page.locator(".rr-lead-card .rr-read-btn").click()
    page.wait_for_selector("#rrReaderDialog[open]")
    page.wait_for_selector("#rrReaderDialog .rr-reader-body p")
    assert seen_article_methods == ["POST"]
    assert "First reader paragraph extracted cleanly" in page.locator("#rrReaderDialog").inner_text()
    reader_metrics = page.evaluate("""() => {
        const dlg = document.getElementById('rrReaderDialog');
        const cs = getComputedStyle(dlg);
        return { w: dlg.getBoundingClientRect().width, resize: cs.resize, hasHandle: !!dlg.querySelector('.rr-reader-resize') };
    }""")
    assert reader_metrics["w"] >= 760
    assert reader_metrics["resize"] == "both"
    assert reader_metrics["hasHandle"] is True
    page.locator("#rrReaderClose").click()
    page.wait_for_timeout(50)
    assert not page.locator("#rrReaderDialog").evaluate("el => el.open")

    # Phase 4: Bookmark Save / Saved view toggle works without rebuild.
    page.locator(".rr-lead-card .rr-save-btn").click()
    page.wait_for_selector(".rr-lead-card .rr-save-btn.is-saved")
    assert "Saved (1)" in page.locator(".rr-saved-view-btn").inner_text()
    page.locator(".rr-saved-view-btn").click()
    page.wait_for_selector(".rr-back-issue-btn")
    assert "Anne Carson" in page.locator("#readingRoomContent").inner_text()
    page.locator(".rr-back-issue-btn").click()
    page.wait_for_selector(".rr-lead-card")

    # Reload directly on #/tab/reading-room -> Reading Room must still hydrate its content!
    page.reload(wait_until="load")
    page.wait_for_selector("#tab-reading-room.active .rr-lead-title")
    assert "Anne Carson" in page.locator(".rr-lead-title").inner_text()

    # Wait cleanly, then verify full-width middle container at 1440px and direct Agent sidebar toggle.
    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(100)
    widths = page.evaluate(
        "() => ({ shell: document.querySelector('#readingRoomContent').getBoundingClientRect().width, "
        "banner: document.querySelector('.top-banner').getBoundingClientRect().width })"
    )
    assert widths["shell"] > 1120 or widths["banner"] > 1050
    assert abs(widths["shell"] - widths["banner"]) <= 4

    # Toggle the Agent sidebar directly from the Reading Room dashboard (no scene viewer open)
    page.locator("#dashboardAgentBtn").click()
    page.wait_for_selector("#discussPanel:not([hidden])")
    assert page.locator("#utilityTabAnalysis").is_hidden()
    assert page.locator("#utilityTabCodex").is_visible()
    page.locator("#dashboardAgentBtn").click()
    page.wait_for_selector("#discussPanel", state="hidden")

    # Dark theme + 375px phone viewport have no horizontal overflow.
    page.evaluate("() => { document.documentElement.setAttribute('data-theme', 'dark'); }")
    page.set_viewport_size({"width": 375, "height": 760})
    page.wait_for_timeout(100)
    overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 2

    context.close()


def test_reading_room_general_discuss_tools_off_gate(
    browser: Browser,
    server: ProseviewServer,
) -> None:
    _seed_issue(server)

    # 1. When NO tools-off agent is available, Discuss buttons must NEVER appear on Reading Room items.
    ctx1 = browser.new_context(viewport={"width": 1280, "height": 860})
    page1 = ctx1.new_page()
    page1.route(
        "**/api/reading-room/issue*",
        lambda route: route.fetch() if False else None,
    )
    page1.unroute("**/api/reading-room/issue*")
    def _intercept_no_tools_off(route):
        resp = route.fetch()
        data = resp.json()
        data["tools_off_discuss"] = False
        route.fulfill(response=resp, json=data)
    page1.route("**/api/reading-room/issue*", _intercept_no_tools_off)
    page1.route(
        "**/api/discuss/agents",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "ok": True,
                "agents": [
                    {"id": "codex", "label": "Codex", "available": True, "reason": "", "tools_off": False},
                    {"id": "claude", "label": "Claude", "available": False, "reason": "Not installed", "tools_off": True},
                    {"id": "agy", "label": "Agy", "available": True, "reason": "", "tools_off": False},
                ],
            }),
        ),
    )
    page1.goto(server.base_url + "/#/tab/reading-room", wait_until="load")
    page1.wait_for_selector(".rr-lead-title")
    assert page1.locator(".rr-discuss-btn").count() == 0
    ctx1.close()

    # 2. When Claude (tools_off=True) IS available, Discuss appears & opens isolated reading-room dock.
    ctx2 = browser.new_context(viewport={"width": 1280, "height": 860})
    page2 = ctx2.new_page()
    def _intercept_tools_off_ok(route):
        resp = route.fetch()
        data = resp.json()
        data["tools_off_discuss"] = True
        route.fulfill(response=resp, json=data)
    page2.route("**/api/reading-room/issue*", _intercept_tools_off_ok)
    page2.route(
        "**/api/discuss/agents",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "ok": True,
                "agents": [
                    {"id": "codex", "label": "Codex", "available": True, "reason": "", "tools_off": False},
                    {"id": "claude", "label": "Claude", "available": True, "reason": "", "tools_off": True},
                    {"id": "agy", "label": "Agy", "available": True, "reason": "", "tools_off": False},
                ],
            }),
        ),
    )
    page2.route(
        "**/api/discuss/conversations/open",
        lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "ok": True,
                "conversation_id": "conv-rr-test",
                "snapshot": {
                    "conversation_id": "conv-rr-test",
                    "agent": "claude",
                    "document": {"kind": "reading-room", "path": "rr:lead"},
                    "connection": "Live",
                    "messages": [],
                    "approvals": [],
                    "tasks": [],
                    "queue": [],
                },
            }),
        ),
    )
    page2.goto(server.base_url + "/#/tab/reading-room", wait_until="load")
    page2.wait_for_selector(".rr-lead-card .rr-discuss-btn")
    page2.locator(".rr-lead-card .rr-discuss-btn").click()
    page2.wait_for_selector("#discussPanel[data-reading-room-scope='true']:not([hidden])")
    page2.wait_for_selector("#discussContext .rr-discuss-scope-chip")
    assert "Reading Room · No book access" in page2.locator("#discussContext").inner_text()
    assert page2.locator("#discussContextButton").is_hidden()
    assert page2.locator("#utilityTabCodex").is_hidden()
    assert page2.locator("#utilityTabClaude").is_visible()
    ctx2.close()
