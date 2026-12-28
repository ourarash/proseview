"""Browser E2E tests for the Reading Room tab, craft lenses, themes, and phone layout."""

from __future__ import annotations

import base64
import json
import shutil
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
    # Tests share one temporary home, so an earlier one's settings and saved
    # items would change what this one shows.
    if store_dir.is_relative_to(server.home):
        shutil.rmtree(store_dir, ignore_errors=True)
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
        "candidate_count": 32,
        "pre_filtered_count": 9,
        "selection_summary": {
            "raw_fetched": 41,
            "pre_filtered": 9,
            "pre_filtered_counts": {"roundup": 6, "already_featured": 3},
            "candidates": 32,
            "curator_pool": 32,
            "featured": 3,
            "extra_count": 2,
            "rejected_count": 1,
            "rejected_counts": {"roundup": 1},
            "feed_errors": 0,
        },
        "lead": {
            "id": "rr:lead",
            "source_id": "guardian_books",
            "source": "The Guardian Books",
            "monogram": "GB",
            "kind": "essay",
            "url": "https://example.com/anne-carson",
            "title": "Anne Carson's Quiet Architecture",
            "author": "A. Critic",
            "summary": (
                "A sharp portrait of how verse and essay work together on the page, tracking Anne Carson's "
                "revisions from notebook fragments through dramatic monologue, translation exercises, and "
                "restrained lyrical compression across her major collections."
            ),
            "image": "",
            "cached_image": "deadbeef12345678abcd1234.png",
            "published_at": datetime.now(timezone.utc).isoformat(),
            "subscriber": False,
            "ai_publishing": False,
            "reason": "Connects structural restraint with emotional punch.",
            "also_in": [{"id": "rr:alt", "source": "Literary Hub", "url": "https://example.com/lh-alt", "title": "Carson profile"}],
            "selection_meta": {
                "picked_by": "curator",
                "rank": 2,
                "candidate_count": 32,
                "score": 1.38,
                "source_weight": 1.15,
                "source_pts": 0.632,
                "summary_pts": 0.35,
                "freshness_pts": 0.318,
                "image_pts": 0.08,
                "age_days": 0.2,
                "window_days": 21,
                "also_in_count": 1,
            },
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
                "selection_meta": {
                    "picked_by": "curator",
                    "rank": 4,
                    "candidate_count": 32,
                    "score": 1.24,
                    "source_weight": 1.05,
                    "source_pts": 0.578,
                    "summary_pts": 0.33,
                    "freshness_pts": 0.332,
                    "image_pts": 0.0,
                    "age_days": 0.4,
                    "window_days": 14,
                    "also_in_count": 0,
                },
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
                "article_grounded": True,
                "read_minutes": 6,
                "reason": "Concrete contract language authors can ask about.",
                "also_in": [],
                "selection_meta": {
                    "picked_by": "curator",
                    "rank": 6,
                    "candidate_count": 32,
                    "score": 1.18,
                    "source_weight": 1.05,
                    "source_pts": 0.578,
                    "summary_pts": 0.30,
                    "freshness_pts": 0.302,
                    "image_pts": 0.0,
                    "age_days": 1.0,
                    "window_days": 14,
                    "also_in_count": 0,
                },
            },
        ],
        "extra_picks": [
            {
                "id": "rr:extra1",
                "source_id": "lithub",
                "source": "Literary Hub",
                "monogram": "LH",
                "kind": "essay",
                "url": "https://example.com/quiet-paragraphs",
                "title": "On Quiet Paragraphs in Winter Fiction",
                "author": "",
                "summary": "How pacing shifts when chapters open in stillness.",
                "image": "",
                "published_at": datetime.now(timezone.utc).isoformat(),
                "subscriber": False,
                "ai_publishing": False,
                "reason": "",
                "also_in": [],
                "selection_meta": {
                    "picked_by": "extra_fill",
                    "rank": 8,
                    "candidate_count": 32,
                    "score": 1.12,
                    "source_weight": 1.20,
                    "source_pts": 0.66,
                    "summary_pts": 0.24,
                    "freshness_pts": 0.22,
                    "image_pts": 0.0,
                    "age_days": 3.0,
                    "window_days": 21,
                    "also_in_count": 0,
                },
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
    page.wait_for_selector("#sceneTable tbody tr", state="attached")

    # Overview stays about the book (no writer card, no eager Reading Room fetches).
    assert page.locator("#reentryWriter").count() == 0
    assert seen_rr_requests == []

    # Open the Reading Room tab and verify cards + monogram + companion blocks.
    page.locator("#activityBar [data-tab='reading-room']").click()
    page.wait_for_selector(".rr-lead-title")
    assert any("/api/reading-room/issue" in u for u in seen_rr_requests)
    assert "Anne Carson" in page.locator(".rr-lead-title").inner_text()
    assert page.locator(".rr-sub-badge").text_content() == "Subscriber"
    assert page.locator(".rr-ai-badge").text_content() == "AI & publishing"
    assert "Literary Hub" in page.locator(".rr-also-in").inner_text()
    assert page.locator(".rr-writer-quote-card .rr-quote-text").inner_text().startswith("“Positive obsession")
    assert "curated by" in page.locator(".rr-masthead-status").inner_text().lower()
    assert page.locator(".rr-unread-dot").count() == 0
    assert "Refresh" == page.locator(".rr-refresh-btn").inner_text().strip()
    assert page.locator(".rr-refresh-btn").is_enabled()
    seen_refresh_bodies: list[dict] = []
    issue_building = {"active": False}

    def _mock_refresh(route):
        body = json.loads(route.request.post_data or "{}")
        seen_refresh_bodies.append(body)
        issue_building["active"] = True
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "building": True}))

    def _mock_building_issue(route):
        if not issue_building["active"]:
            route.continue_()
            return
        resp = route.fetch()
        payload = resp.json()
        payload["building"] = True
        payload["build_progress"] = issue_building.get("progress") or "Fetching literary feeds…"
        if issue_building.get("ready"):
            payload["partial"] = True
            payload["ready_sections"] = list(issue_building["ready"])
            payload["partial_rev"] = len(issue_building["ready"])
        route.fulfill(status=resp.status, headers=resp.headers, body=json.dumps(payload))

    page.route("**/api/reading-room/issue*", _mock_building_issue)
    page.route("**/api/reading-room/refresh", _mock_refresh)
    page.locator(".rr-refresh-btn").click()
    page.wait_for_selector("#readingRoomContent .rr-sk-lead")
    page.wait_for_selector("#readingRoomContent .rr-refresh-step:has-text('Fetching literary feeds')")
    sk_state = page.evaluate("""() => {
        const line = document.querySelector('#readingRoomContent .rr-sk-line');
        const step = document.querySelector('#readingRoomContent .rr-refresh-step');
        const eta = document.querySelector('#readingRoomContent .rr-refresh-eta');
        const statusEl = document.querySelector('#readingRoomContent .rr-masthead-status.is-working');
        const anim = line ? getComputedStyle(line).animationName : '';
        return {
            skeletonCount: document.querySelectorAll('.rr-stream .rr-skeleton-card').length,
            craftVisible: !!document.querySelector('.rr-craft-card'),
            staleLeadCount: document.querySelectorAll('.rr-lead-card').length,
            staleCompanionCount: document.querySelectorAll('.rr-writer-quote-card, .rr-onthisday-card, .rr-agents-card').length,
            animName: anim,
            stepAnim: step ? getComputedStyle(step).animationName : '',
            etaAnim: eta ? getComputedStyle(eta).animationName : '',
            statusAnim: statusEl ? getComputedStyle(statusEl).animationName : '',
            status: document.querySelector('.rr-masthead-status')?.textContent || '',
            bannerText: document.querySelector('.rr-refresh-banner')?.textContent || '',
        };
    }""")
    assert sk_state["skeletonCount"] >= 6
    assert sk_state["craftVisible"] is True
    assert sk_state["staleLeadCount"] == 0
    assert sk_state["staleCompanionCount"] == 0
    assert sk_state["animName"] == "rrShimmer"
    assert sk_state["stepAnim"] == "rrTextShimmer"
    assert sk_state["etaAnim"] == "rrTextShimmer"
    assert sk_state["statusAnim"] == "rrTextShimmer"
    assert "Fetching literary feeds" in sk_state["bannerText"]

    # Partial issue: finished sections render as soon as they are ready; the rest stay skeletons.
    issue_building["progress"] = "Fetching Writer of the Day & On This Day..."
    issue_building["ready"] = ["craft", "articles"]
    page.wait_for_selector("#readingRoomContent .rr-lead-card")
    partial_state = page.evaluate("""() => ({
        lead: document.querySelectorAll('.rr-lead-card').length,
        writer: document.querySelectorAll('.rr-writer-quote-card').length,
        skeletons: [...document.querySelectorAll('.rr-stream .rr-skeleton-card .rr-section-eyebrow')].map(e => e.textContent),
        banner: document.querySelector('.rr-refresh-banner .rr-refresh-step')?.textContent || '',
    })""")
    assert partial_state["lead"] == 1
    assert partial_state["writer"] == 0
    assert "Writer & quote of the day" in partial_state["skeletons"]
    assert "Literary agents" in partial_state["skeletons"]
    assert "Writer of the Day" in partial_state["banner"]
    # Progress-only polls update text in place without rebuilding the cards.
    page.evaluate("() => { document.querySelector('.rr-lead-card').dataset.keep = '1'; }")
    issue_building["progress"] = "Writing article briefs..."
    page.wait_for_selector("#readingRoomContent .rr-refresh-step:has-text('Writing article briefs')")
    assert page.evaluate("() => document.querySelector('.rr-lead-card')?.dataset.keep") == "1"
    issue_building["ready"] = ["craft", "articles", "almanac"]
    page.wait_for_selector("#readingRoomContent .rr-writer-quote-card")
    assert page.locator(".rr-stream .rr-skeleton-card .rr-section-eyebrow:has-text('Literary agents')").count() == 1
    issue_building["ready"] = []
    issue_building["active"] = False
    page.wait_for_function("() => !document.querySelector('.rr-refresh-btn')?.disabled && document.querySelectorAll('.rr-lead-card').length === 1")
    assert seen_refresh_bodies == [{"force": True}]
    assert "Inspiration refreshed" in page.locator("#sidebarFileToast").inner_text()
    page.unroute("**/api/reading-room/refresh", _mock_refresh)
    page.unroute("**/api/reading-room/issue*", _mock_building_issue)

    # Refresh error (e.g. 429 cooldown floor) restores the button & status instead of leaving "Starting refresh…".
    page.route(
        "**/api/reading-room/refresh",
        lambda route: route.fulfill(
            status=429,
            content_type="application/json",
            body=json.dumps({"ok": False, "rate_limited": True, "error": "Already refreshed recently. Try again in 1 min."}),
        ),
    )
    page.locator(".rr-refresh-btn").click()
    page.wait_for_function("() => (document.querySelector('.rr-masthead-status')?.textContent || '').includes('Try again in 1 min')")
    assert page.locator(".rr-refresh-btn").is_enabled()
    assert page.locator(".rr-refresh-btn").inner_text().strip() == "Refresh"
    page.unroute("**/api/reading-room/refresh")
    # Craft pair shows BOTH Flat and Working + "Why it works:" upfront before opening the famous-books disclosure.
    assert page.locator(".rr-craft-pair .rr-craft-example.is-flat").count() == 1
    assert page.locator(".rr-craft-pair .rr-craft-example.is-working").count() == 1
    assert "Why it works:" in page.locator(".rr-craft-card").inner_text()
    # Category-invented reading times (e.g. "5 min read" / "6 min read") do not appear without real word count/metadata,
    # whereas an article-grounded pick with real read_minutes displays "6 min read" and "Why read:".
    assert "min read" not in page.locator(".rr-lead-card .rr-meta").inner_text().lower()
    assert "Curator's note:" in page.locator(".rr-lead-card").inner_text()
    pick_ai_card = page.locator(".rr-pick-card", has_text="Publishers Tighten AI Clauses")
    assert "6 min read" in pick_ai_card.locator(".rr-meta").inner_text().lower()
    assert "Why read:" in pick_ai_card.inner_text()
    # Examples from famous books are always shown without requiring a disclosure toggle.
    assert page.locator(".rr-craft-more-summary").count() == 0
    assert page.locator(".rr-craft-card .rr-famous-examples").is_visible()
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
    # Single-column layout stacks sections cleanly at matching full width, Craft uses consistent typography, and section tabs filter views cleanly.
    assert page.locator(".rr-stream").count() == 1
    assert page.locator(".rr-section-tabs .rr-section-tab").count() >= 4
    assert page.locator(".rr-magazine-layout, .rr-col-resize, .rr-side-col, .rr-main-col").count() == 0
    single_col = page.evaluate("""() => {
        const lead = document.querySelector('.rr-lead-card')?.getBoundingClientRect();
        const picks = document.querySelector('.rr-picks-grid')?.getBoundingClientRect();
        const craft = document.querySelector('.rr-craft-card')?.getBoundingClientRect();
        const writer = document.querySelector('.rr-writer-quote-card')?.getBoundingClientRect();
        const leadTitleCs = getComputedStyle(document.querySelector('.rr-lead-title'));
        const craftTitleCs = getComputedStyle(document.querySelector('.rr-craft-card .rr-companion-title'));
        const craftBriefCs = getComputedStyle(document.querySelector('.rr-craft-brief'));
        const craftExCs = getComputedStyle(document.querySelector('.rr-craft-example p'));
        const craftWhyCs = getComputedStyle(document.querySelector('.rr-craft-why'));
        const famousSceneCs = getComputedStyle(document.querySelector('.rr-famous-scene'));
        return {
            lead,
            picks,
            craft,
            writer,
            insideStreamFilter: !!document.querySelector('.rr-stream .rr-filter-bar'),
            leadTitleSize: parseFloat(leadTitleCs.fontSize),
            craftTitleSize: parseFloat(craftTitleCs.fontSize),
            briefSize: parseFloat(craftBriefCs.fontSize),
            exSize: parseFloat(craftExCs.fontSize),
            whySize: parseFloat(craftWhyCs.fontSize),
            sceneSize: parseFloat(famousSceneCs.fontSize),
            briefFamily: craftBriefCs.fontFamily,
            exFamily: craftExCs.fontFamily,
            whyFamily: craftWhyCs.fontFamily,
        };
    }""")
    assert single_col["insideStreamFilter"] is True
    assert single_col["lead"] and single_col["picks"] and single_col["craft"] and single_col["writer"]
    assert abs(single_col["lead"]["width"] - single_col["craft"]["width"]) <= 2
    assert single_col["picks"]["bottom"] <= single_col["craft"]["top"] + 2
    assert single_col["craft"]["bottom"] <= single_col["writer"]["top"] + 2
    assert abs(single_col["craftTitleSize"] - single_col["leadTitleSize"]) <= 1.0
    assert single_col["craftTitleSize"] >= 21.0
    assert abs(single_col["exSize"] - single_col["briefSize"]) <= 0.5
    assert abs(single_col["whySize"] - single_col["briefSize"]) <= 0.5
    assert abs(single_col["sceneSize"] - single_col["briefSize"]) <= 0.5
    assert single_col["exFamily"] == single_col["briefFamily"] == single_col["whyFamily"]
    assert page.locator("#readingRoomContent .rr-action-btn").count() <= 16
    assert page.locator("#readingRoomContent button:visible").count() <= 35

    # Section tabs combine Writer & On this day into "Writer & history", preserve max height / scroll anchor across tabs, and return to All.
    assert page.locator(".rr-section-tabs .rr-section-tab").count() >= 4
    assert page.locator(".rr-section-tab[data-rr-section='writer'], .rr-section-tab[data-rr-section='otd']").count() == 0
    tab_anchor_before = page.evaluate("""() => {
        const scroller = [document.getElementById('mainContent'), document.scrollingElement]
            .find((el) => el && el.scrollHeight > el.clientHeight + 20) || window;
        if (scroller === window) window.scrollTo(0, 140);
        else scroller.scrollTop = 140;
        const nav = document.querySelector('.rr-section-tabs');
        const stream = document.querySelector('.rr-stream');
        return {
            navTop: nav ? nav.getBoundingClientRect().top : 0,
            streamH: stream ? stream.getBoundingClientRect().height : 0,
        };
    }""")
    page.locator(".rr-section-tab[data-rr-section='craft']").click()
    page.wait_for_selector(".rr-section-tab[data-rr-section='craft'].is-active")
    assert page.locator(".rr-craft-card").count() == 1
    assert page.locator(".rr-lead-card, .rr-writer-quote-card, .rr-otd-card, .rr-filter-bar").count() == 0
    tab_anchor_after_craft = page.evaluate("""() => ({
        navTop: document.querySelector('.rr-section-tabs')?.getBoundingClientRect().top || 0,
        streamH: document.querySelector('.rr-stream')?.getBoundingClientRect().height || 0,
    })""")
    assert abs(tab_anchor_after_craft["navTop"] - tab_anchor_before["navTop"]) <= 2
    assert tab_anchor_after_craft["streamH"] >= tab_anchor_before["streamH"] - 2
    page.locator(".rr-section-tab[data-rr-section='almanac']").click()
    page.wait_for_selector(".rr-section-tab[data-rr-section='almanac'].is-active")
    assert page.locator(".rr-writer-quote-card").count() == 1
    assert page.locator(".rr-otd-card").count() == 1
    assert page.locator(".rr-craft-card, .rr-lead-card").count() == 0
    tab_anchor_after_almanac = page.evaluate("""() => ({
        navTop: document.querySelector('.rr-section-tabs')?.getBoundingClientRect().top || 0,
        streamH: document.querySelector('.rr-stream')?.getBoundingClientRect().height || 0,
    })""")
    assert abs(tab_anchor_after_almanac["navTop"] - tab_anchor_before["navTop"]) <= 2
    assert tab_anchor_after_almanac["streamH"] >= tab_anchor_before["streamH"] - 2
    page.locator(".rr-section-tab[data-rr-section='all']").click()
    page.wait_for_selector(".rr-section-tab[data-rr-section='all'].is-active")
    assert page.locator(".rr-lead-card").count() == 1 and page.locator(".rr-craft-card").count() == 1
    page.evaluate("""() => {
        const scroller = [document.getElementById('mainContent'), document.scrollingElement]
            .find((el) => el && el.scrollHeight > el.clientHeight + 20) || window;
        if (scroller === window) window.scrollTo(0, 0);
        else scroller.scrollTop = 0;
    }""")

    # Desktop lead card wraps prose under the floated thumbnail and keeps actions anchored cleanly below.
    lead_wrap = page.evaluate("""() => {
        const card = document.querySelector('.rr-lead-card');
        const img = card?.querySelector('.rr-media.is-lead')?.getBoundingClientRect();
        const reason = card?.querySelector('.rr-reason')?.getBoundingClientRect();
        const actions = card?.querySelector('.rr-card-actions')?.getBoundingClientRect();
        return { img, reason, actions };
    }""")
    assert lead_wrap["img"] and lead_wrap["reason"] and lead_wrap["actions"]
    assert lead_wrap["reason"]["left"] <= lead_wrap["img"]["left"] + 4
    assert lead_wrap["actions"]["top"] >= lead_wrap["img"]["bottom"] - 1

    # Selection transparency: Score pick badge + per-card `i` popover (without opening reader) + masthead funnel popover.
    assert page.locator(".rr-pick-card .rr-fill-badge").count() >= 1
    page.locator(".rr-pick-card .rr-why-info").first.click()
    page.wait_for_selector(".rr-why-popover")
    why_text = page.locator(".rr-why-popover").inner_text()
    assert "Rank #" in why_text and "Pre-filter score" in why_text and "pts" in why_text
    pop_scale = page.evaluate("""() => {
        const beforeTitle = parseFloat(getComputedStyle(document.querySelector('.rr-why-popover .rr-pop-title')).fontSize);
        const beforeBody = parseFloat(getComputedStyle(document.querySelector('.rr-why-popover .rr-pop-metrics')).fontSize);
        const slider = document.querySelector('.rr-masthead .rr-text-size-slider');
        slider.value = '135';
        slider.dispatchEvent(new Event('input', { bubbles: true }));
        const afterTitle = parseFloat(getComputedStyle(document.querySelector('.rr-why-popover .rr-pop-title')).fontSize);
        const afterBody = parseFloat(getComputedStyle(document.querySelector('.rr-why-popover .rr-pop-metrics')).fontSize);
        slider.value = '100';
        slider.dispatchEvent(new Event('input', { bubbles: true }));
        return { beforeTitle, afterTitle, beforeBody, afterBody };
    }""")
    assert pop_scale["afterTitle"] > pop_scale["beforeTitle"] * 1.25
    assert pop_scale["afterBody"] > pop_scale["beforeBody"] * 1.25
    # Scrolling does NOT dismiss the popover; only Escape, close button, or clicking outside closes it.
    page.evaluate("() => window.scrollBy(0, 120)")
    page.wait_for_timeout(40)
    assert page.locator(".rr-why-popover").count() == 1
    assert page.locator("#rrReaderDialog[open]").count() == 0
    page.keyboard.press("Escape")
    assert page.locator(".rr-why-popover").count() == 0
    page.locator(".rr-pick-card .rr-why-info").first.click()
    page.wait_for_selector(".rr-why-popover")
    page.locator(".rr-masthead-date").click()
    assert page.locator(".rr-why-popover").count() == 0

    page.locator(".rr-funnel-trigger").click()
    page.wait_for_selector(".rr-funnel-popover")
    funnel_text = page.locator(".rr-funnel-popover").inner_text()
    assert "41 feed items fetched" in funnel_text and "32 unique candidates" in funnel_text
    page.keyboard.press("Escape")
    assert page.locator(".rr-funnel-popover").count() == 0

    # Check 1024px toolbar layout has zero overlap and lead card stacks image above text.
    page.set_viewport_size({"width": 1024, "height": 768})
    layout_1024 = page.evaluate("""() => {
        const rr = document.querySelector('.tab-nav [data-tab="arcs"]')?.getBoundingClientRect();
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

    # Cycling is local; lazy cached images from Today may still finish loading.
    req_count_before = len([url for url in seen_rr_requests if '/api/reading-room/image?' not in url])
    first_craft = page.locator(".rr-craft-card .rr-companion-title").inner_text()
    page.locator(".rr-another-btn").click()
    second_craft = page.locator(".rr-craft-card .rr-companion-title").inner_text()
    assert second_craft != first_craft
    assert len([url for url in seen_rr_requests if '/api/reading-room/image?' not in url]) == req_count_before

    # Fresh example button calls /api/reading-room/craft-example, keeps the old example visible while generating, and Default restores built-in text.
    fresh_payloads: list[dict] = []
    craft_ctrl_metrics = page.evaluate("""() => {
        const sel = document.querySelector('.rr-craft-style-select');
        const fresh = document.querySelector('.rr-fresh-example-btn');
        const tryBtn = document.querySelector('.rr-try-scene-btn');
        const chip = document.querySelector('.rr-craft-model-chip');
        const demo = document.querySelector('.rr-craft-live-demo');
        const more = document.querySelector('.rr-craft-controls');
        return {
            selSize: parseFloat(getComputedStyle(sel).fontSize),
            freshSize: parseFloat(getComputedStyle(fresh).fontSize),
            trySize: tryBtn ? parseFloat(getComputedStyle(tryBtn).fontSize) : null,
            chipSize: chip ? parseFloat(getComputedStyle(chip).fontSize) : null,
            selH: sel.getBoundingClientRect().height,
            freshH: fresh.getBoundingClientRect().height,
            demoH: demo ? demo.getBoundingClientRect().height : 0,
            controlsTop: more ? more.getBoundingClientRect().top : 0,
        };
    }""")
    assert craft_ctrl_metrics["selSize"] >= 13.0
    assert abs(craft_ctrl_metrics["selSize"] - craft_ctrl_metrics["freshSize"]) <= 0.5
    if craft_ctrl_metrics["trySize"] is not None:
        assert abs(craft_ctrl_metrics["trySize"] - craft_ctrl_metrics["freshSize"]) <= 0.5
    if craft_ctrl_metrics["chipSize"] is not None:
        assert abs(craft_ctrl_metrics["chipSize"] - craft_ctrl_metrics["freshSize"]) <= 0.5
    assert craft_ctrl_metrics["selH"] >= 39 and craft_ctrl_metrics["freshH"] >= 39

    held_examples: list = []

    def _mock_fresh_example(route):
        # Held until the test has looked at the refreshing state.
        fresh_payloads.append(json.loads(route.request.post_data or "{}"))
        held_examples.append(route)

    def _answer_fresh_example(route):
        body = fresh_payloads[-1]
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "ok": True,
                "guide_id": body.get("guide_id"),
                "lane_id": body.get("lane_id"),
                "style": body.get("style"),
                "flat": "Nora stood in the hall wondering how the meeting would go.",
                "working": "Nora slid the signed lease beneath the brass paperweight before unlocking the door.",
                "why": "Her concrete preparation lets the reader feel what she wants to protect before a word is spoken.",
            }),
        )

    page.route("**/api/reading-room/craft-example", _mock_fresh_example)
    page.locator(".rr-craft-style-select").select_option("literary")
    old_flat = page.locator(".rr-craft-card .rr-craft-example.is-flat p").inner_text()
    page.locator(".rr-fresh-example-btn").click()
    page.wait_for_selector(".rr-craft-card .rr-craft-live-demo.is-refreshing[aria-busy='true']")
    # The previous example stays readable while the fresh one generates.
    assert page.locator(".rr-craft-card .rr-craft-example.is-flat p").inner_text() == old_flat
    assert page.locator(".rr-craft-card .rr-sk-line").count() == 0
    assert page.locator(".rr-fresh-example-btn.is-working .rr-craft-spinner").count() == 1
    during_gen = page.evaluate("""() => ({
        demoH: document.querySelector('.rr-craft-live-demo')?.getBoundingClientRect().height || 0,
        controlsTop: document.querySelector('.rr-craft-controls')?.getBoundingClientRect().top || 0,
    })""")
    assert during_gen["demoH"] >= craft_ctrl_metrics["demoH"] - 2
    assert abs(during_gen["controlsTop"] - craft_ctrl_metrics["controlsTop"]) <= 2
    for _ in range(200):  # Playwright calls route handlers while it waits.
        if held_examples:
            break
        page.wait_for_timeout(50)
    _answer_fresh_example(held_examples.pop())
    page.wait_for_function("() => document.querySelector('.rr-craft-card')?.innerText.includes('brass paperweight')")
    assert page.locator(".rr-craft-card .rr-craft-live-demo.is-refreshing").count() == 0
    assert fresh_payloads and fresh_payloads[0]["style"] == "literary"
    assert page.locator(".rr-reset-example-btn").is_visible()
    page.locator(".rr-reset-example-btn").click()
    assert "brass paperweight" not in page.locator(".rr-craft-card").inner_text()
    page.unroute("**/api/reading-room/craft-example", _mock_fresh_example)

    # Craft Agent/Model/Effort picker + "Try on <scene>" auto-runs craft workshop in Discuss.
    craft_questions: list[dict] = []
    craft_models_set: list[dict] = []
    craft_opened_agent: dict = {}

    def _mock_craft_models_catalog(route):
        req_body = route.request.post_data_json or {}
        ag = req_body.get("agent") or "codex"
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "ok": True,
                "catalog": {
                    "agent": ag,
                    "default": {"model": "gpt-5.4", "label": "GPT-5.4", "effort": "medium", "source": "config"},
                    "models": [
                        {
                            "id": "gpt-5.4",
                            "label": "GPT-5.4",
                            "default_effort": "medium",
                            "efforts": [
                                {"id": "low", "label": "Low", "description": "Fast"},
                                {"id": "high", "label": "High", "description": "Deep"},
                            ],
                        }
                    ],
                },
            }),
        )

    def _mock_craft_open(route):
        body = route.request.post_data_json or {}
        craft_opened_agent["agent"] = body.get("agent")
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "ok": True,
                "conversation_id": "conv-rr-craft-1",
                "snapshot": {
                    "conversation_id": "conv-rr-craft-1",
                    "document": body.get("document") or {},
                    "agent": body.get("agent") or "claude",
                    "model": {"model": "", "effort": ""},
                    "messages": [],
                    "tasks": [],
                },
            }),
        )

    def _mock_craft_model_set(route):
        craft_models_set.append(route.request.post_data_json or {})
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "model": route.request.post_data_json or {}}))

    def _mock_craft_question(route):
        craft_questions.append(route.request.post_data_json or {})
        route.fulfill(status=202, content_type="application/json", body=json.dumps({"ok": True, "status": "queued"}))

    def _mock_craft_snapshot(route):
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({"ok": True, "snapshot": {"conversation_id": "conv-rr-craft-1", "messages": [], "tasks": [], "model": {"model": "gpt-5.4", "effort": "high"}}}),
        )

    page.route("**/api/discuss/models", _mock_craft_models_catalog)
    page.route("**/api/discuss/conversations/open", _mock_craft_open)
    page.route("**/api/discuss/conversations/*/model", _mock_craft_model_set)
    page.route("**/api/discuss/conversations/*/questions", _mock_craft_question)
    page.route("**/api/discuss/conversations/*/snapshot", _mock_craft_snapshot)
    page.evaluate("() => { if (typeof _discussModelCatalogs === 'object' && _discussModelCatalogs) { Object.keys(_discussModelCatalogs).forEach(k => delete _discussModelCatalogs[k]); } }")

    page.locator(".rr-craft-model-chip").click()
    picker = page.locator("#rrCraftModelPicker")
    assert picker.is_visible()
    page.wait_for_selector('#rrCraftModelPicker [data-discuss-model="gpt-5.4"]')
    picker.locator('[data-discuss-model="gpt-5.4"]').click()
    picker.locator(".discuss-model-effort-slider").focus()
    page.keyboard.press("End")

    # Like Catch me up, the workshop prompt waits in the chat box for the
    # writer to read and send; nothing is asked yet.
    page.locator(".rr-try-scene-btn").click()
    page.wait_for_selector("#discussPanel:not([hidden])")
    page.wait_for_function("() => document.getElementById('discussInput').value.includes('Craft technique workshop:')")
    assert craft_models_set and craft_models_set[-1] == {"model": "gpt-5.4", "effort": "high"}
    assert not craft_questions
    assert page.evaluate("_discussIncludeCurrentDocument") is True
    page.locator("#discussPanel [aria-label='Close discussion'], #discussClose").first.click() if page.locator("#discussClose").count() else None
    # Restore default model choice before exercising real backend scene picker flow.
    page.locator(".rr-craft-model-chip").click()
    page.locator('#rrCraftModelPicker [data-discuss-model=""]').click()
    page.locator(".rr-craft-model-chip").click()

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
    page.unroute("**/api/discuss/models", _mock_craft_models_catalog)
    page.unroute("**/api/discuss/conversations/open", _mock_craft_open)
    page.unroute("**/api/discuss/conversations/*/model", _mock_craft_model_set)
    page.unroute("**/api/discuss/conversations/*/questions", _mock_craft_question)
    page.unroute("**/api/discuss/conversations/*/snapshot", _mock_craft_snapshot)

    # Masthead keeps controls focused without the "Why not?" debug log button.
    assert page.locator(".rr-whynot-btn").count() == 0

    # Settings modal uses dedicated Reading Room tab, stays bounded within 85vh, and scrolls internally.
    page.set_viewport_size({"width": 1024, "height": 768})
    page.locator("#activitySettingsBtn").click()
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
    assert page.locator("#settingsSaveBtn").is_hidden()
    auto_opt_text = page.locator("#settingsReadingRoomCurator option[value='auto']").inner_text()
    assert auto_opt_text == "Auto — recommended"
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
    assert page.locator("#settingsReadingRoomMaxArticles").count() == 1
    page.locator("#settingsReadingRoomMaxArticles").select_option("7")
    page.locator("#settingsReadingRoomMaxArticles").select_option("5")
    assert page.locator("#settingsReadingRoomCurator").count() == 1
    assert page.locator("#settingsReadingRoomCurator").input_value() == "auto"
    assert page.locator("#settingsReadingRoomCuratorModel").count() == 1
    page.locator("#settingsReadingRoomCurator").select_option("off")
    page.wait_for_function("() => (document.querySelector('#settingsReadingRoomCuratorStatus')?.textContent || '').includes('Simple rules pick the issue')")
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
    assert "Writing Stack Exchange" in page.locator(".rr-forums-card").inner_text()
    # When Stack Exchange posts have scores and tags, render the vote chip and tags cleanly.
    def _forum_with_votes(route):
        resp = route.fetch()
        payload = json.loads(resp.text())
        if isinstance(payload.get("issue"), dict):
            payload["issue"]["forums"] = {
                "enabled": True,
                "errors": {},
                "posts": [{
                    "id": "rr:se1",
                    "source_id": "writing_se",
                    "source": "Writing Stack Exchange",
                    "title": "Writing in first person or third person?",
                    "summary": "Comparing interiority vs distance for a debut fantasy manuscript.",
                    "url": "https://writing.stackexchange.com/questions/73046/test",
                    "published_at": "2026-12-08T16:47:21Z",
                    "score": 7,
                    "tags": ["pov", "planning"],
                    "author": "Isabell",
                }],
            }
        route.fulfill(response=resp, body=json.dumps(payload), headers={**resp.headers, "content-type": "application/json"})
    page.route("**/api/reading-room/issue*", _forum_with_votes)
    page.locator(".rr-past-pill").first.click()
    page.wait_for_selector(".rr-forums-card .rr-forum-item")
    assert "7" in page.locator(".rr-forums-card .rr-forum-votes").inner_text()
    assert "pov" in page.locator(".rr-forums-card .rr-forum-tag").first.inner_text()
    seen_forum_sorts: list[str] = []

    def _mock_forum_sort(route):
        req_body = json.loads(route.request.post_data or "{}")
        chosen = str(req_body.get("sort") or "")
        seen_forum_sorts.append(chosen)
        route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "ok": True,
                "forum_sort": chosen,
                "forums": {
                    "enabled": True,
                    "sort": chosen,
                    "errors": {},
                    "posts": [{
                        "id": "rr:se-votes",
                        "source_id": "writing_se",
                        "source": "Writing Stack Exchange",
                        "title": "Top voted craft thread",
                        "summary": "Deep discussion on narrative voice.",
                        "url": "https://writing.stackexchange.com/questions/999/voice",
                        "published_at": "2026-12-01T10:00:00Z",
                        "score": 42,
                        "answer_count": 6,
                        "tags": ["voice"],
                        "author": "Editor",
                    }],
                },
            }),
        )

    page.route("**/api/reading-room/forums", _mock_forum_sort)
    page.locator(".rr-forum-sort-tab[data-sort='votes']").click()
    page.wait_for_function("() => (document.querySelector('.rr-forums-card')?.innerText || '').includes('Top voted craft thread')")
    assert seen_forum_sorts == ["votes"]
    assert page.locator(".rr-forum-sort-tab[data-sort='votes']").get_attribute("aria-pressed") == "true"
    assert "42" in page.locator(".rr-forums-card .rr-forum-votes").inner_text()
    assert "6 answers" in page.locator(".rr-forums-card").inner_text()
    page.unroute("**/api/reading-room/forums", _mock_forum_sort)
    page.unroute("**/api/reading-room/issue*", _forum_with_votes)

    # Odd pick count fills empty hole from extra_picks, and +2 more / Next / Back page through extra articles.
    def _paged_issue(route):
        resp = route.fetch()
        payload = json.loads(resp.text())
        if isinstance(payload.get("issue"), dict):
            payload["max_articles"] = 5
            payload["issue"]["picks"] = [
                {"id": "rr:p1", "source_id": "lh", "source": "Lit Hub", "kind": "essay", "title": "Pick One", "url": "https://example.com/1"},
                {"id": "rr:p2", "source_id": "lh", "source": "Lit Hub", "kind": "essay", "title": "Pick Two", "url": "https://example.com/2"},
                {"id": "rr:p3", "source_id": "lh", "source": "Lit Hub", "kind": "essay", "title": "Pick Three", "url": "https://example.com/3"},
            ]
            payload["issue"]["extra_picks"] = [
                {"id": "rr:e1", "source_id": "lh", "source": "Lit Hub", "kind": "essay", "title": "Extra Fill Four", "url": "https://example.com/4"},
                {"id": "rr:e2", "source_id": "lh", "source": "Lit Hub", "kind": "essay", "title": "Extra Page Five", "url": "https://example.com/5"},
                {"id": "rr:e3", "source_id": "lh", "source": "Lit Hub", "kind": "essay", "title": "Extra Page Six", "url": "https://example.com/6"},
            ]
        route.fulfill(response=resp, body=json.dumps(payload), headers={**resp.headers, "content-type": "application/json"})

    page.route("**/api/reading-room/issue*", _paged_issue)
    page.locator(".rr-past-pill").first.click()
    page.wait_for_selector(".rr-pager")
    # Even pair grid (4 picks on page 1 instead of 3+empty hole).
    assert page.locator(".rr-picks-grid .rr-pick-card").count() == 4
    assert "Extra Fill Four" in page.locator(".rr-picks-grid").inner_text()
    page.locator(".rr-pager-more").click()
    assert page.locator(".rr-picks-grid .rr-pick-card").count() == 6
    page.locator(".rr-past-pill").first.click()
    page.wait_for_selector(".rr-pager-next")
    page.locator(".rr-pager-next").click()
    page.wait_for_selector(".rr-pager-back")
    assert "Extra Page Five" in page.locator(".rr-picks-grid").inner_text()
    page.locator(".rr-pager-back").click()
    assert "Pick One" in page.locator(".rr-picks-grid").inner_text()
    page.unroute("**/api/reading-room/issue*", _paged_issue)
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
                    "My earliest reading memory\nSecond reader paragraph illustrating Pippi Longstocking structural restraint.",
                ],
                "blocks": [
                    {"tag": "h2", "runs": [{"text": "Reading Life"}]},
                    {"tag": "p", "runs": [{"text": "First reader paragraph extracted cleanly without scripts or banners."}]},
                    {
                        "tag": "p",
                        "runs": [
                            {"text": "My earliest reading memory", "bold": True},
                            {"br": True},
                            {"text": "Second reader paragraph illustrating "},
                            {"text": "Pippi Longstocking", "italic": True},
                            {"text": " structural restraint."},
                        ],
                    },
                    {"tag": "blockquote", "runs": [{"text": "Quoted line stays formatted."}]},
                ],
            }),
        )

    page.route("**/api/reading-room/article*", _fulfill_article)
    # Consistent opening: clicking the lead headline opens the in-app Reader modal (with Open original link inside).
    page.locator(".rr-lead-title .rr-article-link").click()
    page.wait_for_selector("#rrReaderDialog[open]")
    page.wait_for_selector("#rrReaderDialog .rr-reader-body p:has-text('First reader paragraph extracted cleanly')")
    assert seen_article_methods == ["POST"]
    assert "First reader paragraph extracted cleanly" in page.locator("#rrReaderDialog").inner_text()
    assert page.locator("#rrReaderDialog .rr-reader-heading.is-h2").inner_text() == "Reading Life"
    assert page.locator("#rrReaderDialog .rr-reader-para strong").inner_text() == "My earliest reading memory"
    assert page.locator("#rrReaderDialog .rr-reader-para br").count() == 1
    assert page.locator("#rrReaderDialog .rr-reader-para em").inner_text() == "Pippi Longstocking"
    assert page.locator("#rrReaderDialog blockquote.rr-reader-quote").inner_text() == "Quoted line stays formatted."
    assert "Open original ↗" in page.locator("#rrReaderDialog").inner_text()
    # Linked Reading Room text-size slider scales cards & Read modal prose without zooming card images.
    scale_check = page.evaluate("""() => {
        const beforeSum = parseFloat(getComputedStyle(document.querySelector('.rr-summary')).fontSize);
        const beforePara = parseFloat(getComputedStyle(document.querySelector('#rrReaderDialog .rr-reader-para')).fontSize);
        const beforeImgW = document.querySelector('.rr-lead-card .rr-media').getBoundingClientRect().width;
        const slider = document.querySelector('#rrReaderDialog .rr-text-size-slider');
        slider.value = '130';
        slider.dispatchEvent(new Event('input', { bubbles: true }));
        const afterSum = parseFloat(getComputedStyle(document.querySelector('.rr-summary')).fontSize);
        const afterPara = parseFloat(getComputedStyle(document.querySelector('#rrReaderDialog .rr-reader-para')).fontSize);
        const afterImgW = document.querySelector('.rr-lead-card .rr-media').getBoundingClientRect().width;
        const mastheadVal = document.querySelector('.rr-masthead .rr-text-size-slider')?.value;
        slider.value = '100';
        slider.dispatchEvent(new Event('input', { bubbles: true }));
        return { beforeSum, afterSum, beforePara, afterPara, beforeImgW, afterImgW, mastheadVal };
    }""")
    assert scale_check["afterSum"] > scale_check["beforeSum"] * 1.2
    assert scale_check["afterPara"] > scale_check["beforePara"] * 1.2
    assert abs(scale_check["afterImgW"] - scale_check["beforeImgW"]) <= 1
    assert scale_check["mastheadVal"] == "130"
    reader_metrics = page.evaluate("""() => {
        const dlg = document.getElementById('rrReaderDialog');
        const cs = getComputedStyle(dlg);
        const r = dlg.getBoundingClientRect();
        const closeRect = document.getElementById('rrReaderClose')?.getBoundingClientRect();
        return {
            w: r.width,
            top: r.top,
            bottom: r.bottom,
            vh: window.innerHeight,
            resize: cs.resize,
            hasHandle: !!dlg.querySelector('.rr-reader-resize'),
            activeId: document.activeElement ? document.activeElement.id : '',
            activeClass: document.activeElement ? document.activeElement.className : '',
            closeH: closeRect ? closeRect.height : 0,
        };
    }""")
    assert reader_metrics["w"] >= 980
    assert reader_metrics["resize"] == "both"
    assert reader_metrics["hasHandle"] is True
    assert reader_metrics["top"] >= 0
    assert reader_metrics["bottom"] <= reader_metrics["vh"]
    assert reader_metrics["activeId"] == "rrReaderTitle"
    assert "rr-reader-resize" not in reader_metrics["activeClass"]
    assert reader_metrics["closeH"] >= 39
    # Grab-and-move header shifts dialog position; clicking modal padding keeps it open; clicking outside closes it.
    head_box = page.locator("#rrReaderDialog .rr-reader-head").bounding_box()
    before_box = page.locator("#rrReaderDialog").bounding_box()
    assert head_box and before_box
    drag_x = head_box["x"] + head_box["width"] * 0.35
    drag_y = head_box["y"] + 12
    page.mouse.move(drag_x, drag_y)
    page.mouse.down()
    page.mouse.move(drag_x + 48, drag_y + 24, steps=4)
    page.mouse.up()
    moved_box = page.locator("#rrReaderDialog").bounding_box()
    assert moved_box and abs(moved_box["x"] - before_box["x"] - 48) <= 4 and abs(moved_box["y"] - before_box["y"] - 24) <= 4
    page.mouse.click(moved_box["x"] + 6, moved_box["y"] + 6)
    assert page.locator("#rrReaderDialog").evaluate("el => el.open") is True
    # ArrowRight navigates articles cleanly inside the reader (does not resize); clicking backdrop closes & restores focus.
    page.keyboard.press("ArrowRight")
    page.wait_for_timeout(80)
    assert page.locator("#rrReaderTitle").inner_text() != "Anne Carson's Quiet Architecture"
    page.mouse.click(max(2.0, moved_box["x"] - 20), moved_box["y"] + 40)
    page.wait_for_timeout(50)
    assert not page.locator("#rrReaderDialog").evaluate("el => el.open")
    returned_inside = page.evaluate("() => !!(document.activeElement && document.activeElement.closest('#readingRoomContent'))")
    assert returned_inside is True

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
    # The top bar now runs edge to edge, so the shell is measured against the
    # tab's own content box: it fills the middle column, not a narrow measure.
    widths = page.evaluate(
        """() => { const panel = document.querySelector('#tab-reading-room'); const cs = getComputedStyle(panel);
            return { shell: document.querySelector('#readingRoomContent').getBoundingClientRect().width,
                     column: panel.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) }; }"""
    )
    assert widths["shell"] > 1050
    assert abs(widths["shell"] - widths["column"]) <= 4

    # Toggle the Agent sidebar directly from the Reading Room dashboard (no scene viewer open)
    page.locator("#dashboardAgentBtn").click()
    page.wait_for_selector("#discussPanel:not([hidden])")
    assert page.locator("#utilityTabAnalysis").is_hidden()
    assert page.locator("#utilityTabCodex").is_visible()
    page.locator("#dashboardAgentBtn").click()
    page.wait_for_selector("#discussPanel", state="hidden")

    # Hit targets measure >= 40px tall across chips, actions, and archive pills.
    hit_heights = page.evaluate("""() => {
        const sels = ['.rr-filter-chip', '.rr-lead-card .rr-read-btn', '.rr-past-pill', '.rr-refresh-btn'];
        return sels.map(s => {
            const el = document.querySelector(s);
            return el ? Math.round(el.getBoundingClientRect().height) : 0;
        });
    }""")
    assert all(h >= 39 for h in hit_heights), hit_heights

    # Dark theme + 375px phone viewport expand to full mobile width with zero overflow or media bleed.
    page.evaluate("() => { document.documentElement.setAttribute('data-theme', 'dark'); }")
    page.set_viewport_size({"width": 375, "height": 760})
    page.wait_for_timeout(100)
    phone_metrics = page.evaluate("""() => {
        const rr = document.getElementById('readingRoomContent')?.getBoundingClientRect();
        const lead = document.querySelector('.rr-lead-card')?.getBoundingClientRect();
        const media = document.querySelector('.rr-lead-card .rr-media')?.getBoundingClientRect();
        return {
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            rrW: rr ? rr.width : 0,
            leadW: lead ? lead.width : 0,
            mediaW: media ? media.width : 0,
        };
    }""")
    assert phone_metrics["overflow"] <= 2
    assert phone_metrics["rrW"] >= 300
    assert phone_metrics["mediaW"] <= phone_metrics["leadW"] + 2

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
    # The craft card's "Discuss in chat" opens ordinary chat, which the
    # tools-off gate does not cover; only the article Discuss is gated.
    assert page1.locator(".rr-discuss-btn:not(.rr-craft-discuss-btn)").count() == 0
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
    assert "Inspiration · No book access" in page2.locator("#discussContext").inner_text()
    assert page2.locator("#discussContextButton").is_hidden()
    assert page2.locator("#utilityTabCodex").is_hidden()
    assert page2.locator("#utilityTabClaude").is_visible()
    ctx2.close()


def test_forum_sources_memory_saved_snapshots_and_phone_tabs(browser: Browser, server: ProseviewServer, tmp_path: Path) -> None:
    """Use real local POST/cache/settings paths without external forum requests."""
    _seed_issue(server)
    store = _state_dir_for(server)
    (store / 'saved.json').write_text(json.dumps({'items': []}))
    now = datetime.now(timezone.utc).isoformat()
    (store / 'settings.json').write_text(json.dumps({
        'forums_enabled': True,
        'forum_sources': ['writing_se', 'writing_forums', 'sff_writing', 'sff_publishing', 'worldbuilding_se'],
    }))
    names = {'writing_se': 'Writing Stack Exchange', 'writing_forums': 'Writing Forums',
             'sff_chronicles': 'SFF Chronicles', 'worldbuilding_se': 'Worldbuilding Stack Exchange'}
    def posts(group, suffix):
        return [{
            'id': f'forum:{group}:{suffix}:{i}', 'kind': 'forum', 'source_id': group, 'source': names[group],
            'monogram': {'writing_se': 'WS', 'writing_forums': 'WF', 'sff_chronicles': 'SC', 'worldbuilding_se': 'WB'}[group],
            'title': f'{names[group]} {suffix} thread {i}', 'url': f'https://example.com/{group}/{suffix}/{i}',
            'summary': 'A discussion of narrative voice, character and revision.', 'author': 'A Writer',
            'published_at': now if group.endswith('_se') else '', 'last_activity_at': now,
            **({'score': i + 4, 'answer_count': 2, 'accepted': True} if group.endswith('_se')
               else {'reply_count': i + 6, 'section': 'Writing Discussion'}),
        } for i in range(14)]
    cache = {'sources': {}}
    for feed, group in [('writing_se', 'writing_se'), ('writing_forums', 'writing_forums'),
                        ('sff_writing', 'sff_chronicles'), ('sff_publishing', 'sff_chronicles'),
                        ('worldbuilding_se', 'worldbuilding_se')]:
        cache['sources'][feed] = {
            sort: {'posts': posts(group, sort), 'fetched_at': now, 'attempted_at': now, 'error': ''}
            for sort in (['hot', 'votes', 'activity'] if group.endswith('_se') else ['activity'])
        }
    (store / 'forums.json').write_text(json.dumps(cache))
    context = browser.new_context(viewport={'width': 1280, 'height': 860})
    context.route('https://example.com/**', lambda route: route.fulfill(status=200, body='Discussion'))
    page = context.new_page()
    page.goto(server.base_url, wait_until='load')
    page.locator('#activityBar [data-tab="reading-room"]').click()
    card = page.locator('.rr-forums-card')
    page.wait_for_selector('.rr-forum-item')
    assert card.locator('.rr-forum-source-tab').count() == 5
    assert card.locator('.rr-forum-sort-tab').count() == 6
    assert card.locator('.rr-forum-item').count() == 10
    assert 'Accepted answer' in card.inner_text()
    card.locator('.rr-forum-more').click()
    assert card.locator('.rr-forum-item').count() == 14
    card.locator('.rr-forum-more').click()
    assert card.locator('.rr-forum-item').count() == 10

    card.locator('[data-source="writing_forums"]').click()
    page.wait_for_function("() => document.querySelector('.rr-forum-source-tab[data-source=writing_forums]')?.getAttribute('aria-pressed') === 'true' && document.querySelector('.rr-forums-card')?.getAttribute('aria-busy') === 'false'")
    assert card.locator('.rr-forum-sort-tab').all_text_contents() == ['Recently active', 'Most replies']
    assert page.locator(':focus').get_attribute('data-source') == 'writing_forums'
    card.locator('[data-sort="replies"]').click()
    page.wait_for_function("() => document.querySelector('.rr-forum-sort-tab[data-sort=replies]')?.getAttribute('aria-pressed') === 'true' && document.querySelector('.rr-forums-card')?.getAttribute('aria-busy') === 'false'")
    assert 'Lifetime replies' in card.inner_text()
    assert '19' in card.locator('.rr-forum-votes').first.inner_text()
    assert page.locator(':focus').get_attribute('data-sort') == 'replies'

    card.locator('[data-source="writing_se"]').click()
    page.wait_for_selector('.rr-forum-sort-tab[data-sort=votes]')
    page.wait_for_function("() => document.querySelector('.rr-forums-card')?.getAttribute('aria-busy') === 'false'")
    card.locator('[data-sort="votes"]').click()
    page.wait_for_function("() => document.querySelector('.rr-forum-sort-tab[data-sort=votes]')?.getAttribute('aria-pressed') === 'true' && document.querySelector('.rr-forums-card')?.getAttribute('aria-busy') === 'false'")
    card.locator('[data-source="writing_forums"]').click()
    page.wait_for_function("() => document.querySelector('.rr-forum-sort-tab[data-sort=replies]')?.getAttribute('aria-pressed') === 'true' && document.querySelector('.rr-forums-card')?.getAttribute('aria-busy') === 'false'")
    page.reload(wait_until='load')
    page.wait_for_selector('.rr-forum-sort-tab[data-sort=replies][aria-pressed=true]')
    assert card.locator('[data-source="writing_forums"]').get_attribute('aria-pressed') == 'true'

    card.locator('.rr-save-btn').first.click()
    page.wait_for_selector('.rr-forums-card .rr-save-btn.is-saved')
    page.get_by_role('button', name='Saved (1)', exact=True).click()
    page.wait_for_selector('.rr-saved-drawer')
    assert 'When saved' in page.locator('.rr-saved-drawer').inner_text()
    assert '19 replies' in page.locator('.rr-saved-drawer').inner_text()
    assert page.locator('.rr-saved-drawer .rr-read-btn, .rr-saved-drawer .rr-discuss-btn').count() == 0
    with page.expect_popup() as popup:
        page.locator('.rr-saved-drawer .rr-article-link').click()
    popup.value.close()
    assert page.locator('#rrReaderDialog[open]').count() == 0
    page.keyboard.press('Escape')
    page.wait_for_selector('.rr-forums-card')

    page.set_viewport_size({'width': 375, 'height': 812})
    card.locator('[data-source="worldbuilding_se"]').click()
    page.wait_for_function("() => document.querySelector('.rr-forum-source-tab[data-source=worldbuilding_se]')?.getAttribute('aria-pressed') === 'true' && document.querySelector('.rr-forums-card')?.getAttribute('aria-busy') === 'false'")
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    page.wait_for_function("""() => {
        const chosen = document.querySelector('.rr-forum-source-tab.is-active').getBoundingClientRect();
        const strip = document.querySelector('.rr-forum-source-tabs').getBoundingClientRect();
        return chosen.left >= strip.left - 1 && chosen.right <= strip.right + 1;
    }""")
    card.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'forums-phone.png'))
    card.locator('[data-source="worldbuilding_se"]').focus()
    page.keyboard.press('ArrowRight')
    page.wait_for_function("() => document.querySelector('.rr-forum-source-tab[data-source=all]')?.getAttribute('aria-pressed') === 'true' && document.querySelector('.rr-forums-card')?.getAttribute('aria-busy') === 'false'")
    assert card.locator('.rr-forum-sort-tab').count() == 0
    assert card.locator('.rr-forum-source-badge').count() == 10
    assert 'balanced mix' in card.inner_text()
    page.set_viewport_size({'width': 1280, 'height': 860})
    card.scroll_into_view_if_needed()
    page.screenshot(path=str(tmp_path / 'forums-desktop.png'))
    bad_status = page.evaluate("""async () => (await fetch('/api/reading-room/forums', {
        method: 'POST', headers: pvHeaders(), body: JSON.stringify({source: 'writing_forums', sort: 'creation'})
    })).status""")
    assert bad_status == 400
    page.locator('#activitySettingsBtn').click()
    page.locator('#settingsTabReadingroom').click()
    checkbox = page.locator('[data-forum-source="worldbuilding_se"]')
    checkbox.uncheck()
    page.wait_for_function("() => document.querySelector('#settingsReadingRoomForumSourcesStatus')?.textContent.startsWith('Saved.')")
    assert page.locator(':focus').get_attribute('data-forum-source') == 'worldbuilding_se'
    assert page.locator('#settingsReadingRoomForumSources input').count() == 6
    settings_box = page.locator('#settingsDialog').bounding_box()
    assert settings_box
    page.mouse.click(max(2.0, settings_box['x'] - 24), settings_box['y'] + 40)
    page.wait_for_function("() => !document.getElementById('settingsDialog')?.open")
    page.wait_for_function("() => document.querySelectorAll('.rr-forum-source-tab').length === 4")
    assert card.locator('[data-source="worldbuilding_se"]').count() == 0
    context.close()
