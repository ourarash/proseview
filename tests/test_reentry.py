from __future__ import annotations

import json
import os
import subprocess
from datetime import date, timedelta
from pathlib import Path

from proseview.config import Config
from proseview.discuss import DiscussManager
from proseview.generator import _render_progress_card, _render_recent_changes_card, build_dashboard
from proseview.goals import Goals, days_since_last_active
from proseview.reentry import (
    extract_closing_excerpt,
    extract_last_breadcrumb,
    generate_reentry_brief,
    get_cached_reentry_state,
    select_hero_scene,
    select_quick_todo_scene,
    select_reentry_alternatives,
    verify_grounded_push,
)
from proseview.repo import recent_changes
from proseview.scenes import collect_scene_stats, filter_scenes, sort_scenes
from .transport_fakes import CodexFakeClient


def _write_scene(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def test_days_since_last_active_and_calm_return_card():
    today = date(2026, 12, 13)
    six_days_ago = (today - timedelta(days=6)).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    rhythm = {
        "days": [
            {"date": six_days_ago, "written": 410, "cut": 0, "active": True},
            {"date": yesterday, "written": 0, "cut": 0, "active": False},
            {"date": today.isoformat(), "written": 0, "cut": 0, "active": False},
        ],
        "current_streak": 0,
        "longest_streak": 7,
        "active_days": 1,
    }
    days_away, last_iso = days_since_last_active(rhythm, today=today)
    assert days_away == 6
    assert last_iso == six_days_ago

    fake = Goals(
        rolling_velocity=0.0,
        streak_days=0,
        per_chapter_target=5000,
        per_chapter_current=3000,
        words_added_today=0,
        scenes_touched_today=0,
        head_total_words=15000,
        head_chapter_count=5,
        baseline_date=yesterday,
        rhythm=rhythm,
    )
    html = _render_progress_card(fake, Config(), total_words=15000, scene_count=6)
    # The greeting lives on the re-entry card; Progress just drops the zeros.
    assert "Welcome back" not in html
    assert "Writing streak" not in html
    assert "Scenes changed today" not in html
    assert "Words a day" not in html


def test_hero_scene_fallback_when_no_recent_changes_and_mtimes_tie(tmp_path: Path):
    _write_scene(
        tmp_path / "manuscript" / "ch01" / "01-dock.md",
        "---\ntitle: The Dock\nstatus: done\n---\n\nFog clung to the pilings.\n\n<!-- TODO: Check tide -->\n",
    )
    _write_scene(
        tmp_path / "manuscript" / "ch02" / "01-office.md",
        "---\ntitle: Harbor Office\nstatus: draft\ngoal: Copy the ledger\nconflict: Footsteps outside\n---\n\n"
        "She shut the **leather** ledger before he saw the ink.\n\n<!-- NOTE: Have Elena pocket the receipt -->\n",
    )
    _write_scene(
        tmp_path / "manuscript" / "ch03" / "01-epilogue.md",
        "---\ntitle: Epilogue\nstatus: done\n---\n\nThe harbor cleared by noon.\n",
    )

    fixed_ts = 1_700_000_000.0
    for p in (tmp_path / "manuscript").rglob("*.md"):
        os.utime(p, (fixed_ts, fixed_ts))

    cfg = Config.load(tmp_path)
    scenes = sort_scenes(filter_scenes(collect_scene_stats(tmp_path, cfg.manuscript_subdir), "all", cfg), "path", False)
    recent, _ = recent_changes(tmp_path, cfg)
    assert recent == []

    # With tied mtimes and no git history, pick the last non-done scene (ch02/01-office.md).
    hero, _ = select_hero_scene(scenes, recent, tmp_path, cfg, display_scenes=scenes)
    assert hero is not None
    assert hero.title == "Harbor Office"

    excerpt = extract_closing_excerpt(hero)
    assert "leather" in excerpt
    assert "**" not in excerpt
    assert "NOTE:" not in excerpt

    crumb = extract_last_breadcrumb(hero)
    assert crumb == ("NOTE", "Have Elena pocket the receipt", True)

    quick = select_quick_todo_scene(scenes, cfg, exclude_path="ch02/01-office.md")
    assert quick is not None
    assert quick["scene_path"] == "ch01/01-dock.md"

    dash = build_dashboard(tmp_path, cfg)
    assert "Pick up where you left off" in dash
    assert "Harbor Office" in dash
    assert "Have Elena pocket the receipt" in dash
    assert "Continue writing" in dash
    assert "The Dock" in dash


def test_hero_scene_prefers_git_latest_when_mtimes_tie(tmp_path: Path):
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)

    s1 = tmp_path / "manuscript" / "ch01" / "01-first.md"
    s2 = tmp_path / "manuscript" / "ch01" / "02-second.md"
    _write_scene(s1, "---\ntitle: First\nstatus: draft\n---\n\nOpening line.\n")
    _write_scene(s2, "---\ntitle: Second\nstatus: draft\n---\n\nMiddle line.\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)

    # Touch s1 in a newer commit, then force identical old mtimes on disk.
    _write_scene(s1, "---\ntitle: First\nstatus: draft\n---\n\nOpening line revised.\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "revise first"], cwd=tmp_path, check=True, capture_output=True)

    old_ts = 1_700_000_000.0
    os.utime(s1, (old_ts, old_ts))
    os.utime(s2, (old_ts, old_ts))

    cfg = Config.load(tmp_path)
    scenes = sort_scenes(filter_scenes(collect_scene_stats(tmp_path, cfg.manuscript_subdir), "all", cfg), "path", False)
    hero, _ = select_hero_scene(scenes, [], tmp_path, cfg, display_scenes=scenes)
    assert hero is not None
    assert hero.title == "First"


def test_reentry_cache_invalidation_and_verbatim_quote_guard(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    _write_scene(
        tmp_path / "manuscript" / "ch01" / "01-prev.md",
        "---\ntitle: Previous\n---\n\nMarcus handed her the brass key without looking up.\n",
    )
    _write_scene(
        tmp_path / "manuscript" / "ch01" / "02-hero.md",
        "---\ntitle: Hero\ngoal: Open the desk\n---\n\n"
        "Even his apologies sounded like receipts.\n\n"
        "She shut the ledger before he saw the ink.\n",
    )

    cfg = Config.load(tmp_path)
    scenes = sort_scenes(filter_scenes(collect_scene_stats(tmp_path, cfg.manuscript_subdir), "all", cfg), "path", False)

    # Verify verbatim quote filtering directly.
    kept = verify_grounded_push(
        {"type": "own_line", "quote": "Even his apologies sounded like receipts.", "scene_path": "ch01/02-hero.md", "note": "Sharp voice."},
        scenes,
        cfg,
    )
    assert kept is not None and kept["quote"] == "Even his apologies sounded like receipts."

    dropped = verify_grounded_push(
        {"type": "own_line", "quote": "This line was never in the manuscript at all.", "scene_path": "ch01/02-hero.md", "note": "Hallucinated."},
        scenes,
        cfg,
    )
    assert dropped is None

    payload = json.dumps({
        "where_you_are": "Elena has the ledger open while Marcus returns.",
        "start_here": "Open with Marcus setting down the lantern.",
        "sparks": [
            {"label": "Misdirection", "text": "She slides the receipt under her cuff."},
            {"label": "Pressure", "text": "He asks why the drawer is unlocked."},
        ],
        "grounded_push": {
            "type": "own_line",
            "quote": "Even his apologies sounded like receipts.",
            "scene_path": "ch01/02-hero.md",
            "note": "Keep that edge.",
        },
    })

    calls = {"count": 0}

    class FakeCodex(CodexFakeClient):
        def request(self, method, params, *, timeout=None):
            if method == "turn/start":
                calls["count"] += 1
                thread_id = params["threadId"]
                self.callback({
                    "method": "item/agentMessage/delta",
                    "params": {
                        "threadId": thread_id,
                        "turnId": "turn-1",
                        "delta": payload,
                    },
                })
                self.callback({
                    "method": "turn/completed",
                    "params": {
                        "threadId": thread_id,
                        "turn": {"id": "turn-1", "status": "completed"},
                    },
                })
                return {"turn": {"id": "turn-1", "status": "inProgress"}}
            return super().request(method, params, timeout=timeout)

    manager = DiscussManager(tmp_path, client_factory=lambda cb, _agent=None: FakeCodex(cb))
    try:
        res1 = generate_reentry_brief(tmp_path, "ch01/02-hero.md", agent="codex", discuss_manager=manager, cfg=cfg)
        assert res1["ok"] and not res1["cached"]
        assert calls["count"] == 1
        assert res1["brief"]["grounded_push"]["quote"] == "Even his apologies sounded like receipts."

        # Unchanged hero + preceding scene hits cache without calling agent.
        res2 = generate_reentry_brief(tmp_path, "ch01/02-hero.md", agent="codex", discuss_manager=manager, cfg=cfg)
        assert res2["cached"]
        assert calls["count"] == 1

        # Editing the preceding scene invalidates the cache even though hero mtime didn't change.
        _write_scene(
            tmp_path / "manuscript" / "ch01" / "01-prev.md",
            "---\ntitle: Previous\n---\n\nMarcus pocketed the brass key and slammed the door.\n",
        )
        scenes_after = sort_scenes(filter_scenes(collect_scene_stats(tmp_path, cfg.manuscript_subdir), "all", cfg), "path", False)
        state = get_cached_reentry_state(tmp_path, "ch01/02-hero.md", scenes_after, cfg)
        assert not state["has_brief"]
    finally:
        manager.close()


def test_reentry_card_welcomes_back_after_a_break(tmp_path: Path):
    _write_scene(
        tmp_path / "manuscript" / "ch01" / "01-office.md",
        "---\ntitle: Harbor Office\n---\n\nShe shut the ledger before he saw the ink.\n",
    )
    cfg = Config.load(tmp_path)
    scenes = sort_scenes(filter_scenes(collect_scene_stats(tmp_path, cfg.manuscript_subdir), "all", cfg), "path", False)
    away = _render_recent_changes_card([], True, cfg, scenes=scenes, display_scenes=scenes, root=tmp_path, days_away=6)
    assert "Welcome back" in away
    assert "6 days ago" in away
    assert 'id="reentryWriter"' not in away
    here = _render_recent_changes_card([], True, cfg, scenes=scenes, display_scenes=scenes, root=tmp_path, days_away=0)
    assert "Welcome back" not in here

    dash = build_dashboard(tmp_path, cfg)
    assert 'class="overview-desk-row"' in dash
    assert dash.index('id="progressTitle"') < dash.index('id="reentryCard"')
    assert 'id="reentryWriter"' not in dash
    assert 'id="reentryBriefBox"' not in dash
    assert 'id="reentryCatchupBtn"' in dash
    assert 'id="reentryModelPicker"' in dash


def test_hero_scene_prefers_newer_file_over_newer_commit(tmp_path: Path):
    """An uncommitted edit says more about where the writer stopped than git does."""
    subprocess.run(["git", "init"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=tmp_path, check=True)
    s1 = tmp_path / "manuscript" / "ch01" / "01-first.md"
    s2 = tmp_path / "manuscript" / "ch01" / "02-second.md"
    _write_scene(s1, "---\ntitle: First\n---\n\nOpening line.\n")
    _write_scene(s2, "---\ntitle: Second\n---\n\nMiddle line.\n")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=tmp_path, check=True, capture_output=True)
    _write_scene(s1, "---\ntitle: First\n---\n\nOpening line revised.\n")
    subprocess.run(["git", "commit", "-am", "revise first"], cwd=tmp_path, check=True, capture_output=True)

    os.utime(s1, (1_700_000_000.0, 1_700_000_000.0))   # committed last, edited long ago
    os.utime(s2, (1_700_500_000.0, 1_700_500_000.0))   # edited later, never recommitted

    cfg = Config.load(tmp_path)
    scenes = sort_scenes(filter_scenes(collect_scene_stats(tmp_path, cfg.manuscript_subdir), "all", cfg), "path", False)
    hero, _ = select_hero_scene(scenes, [], tmp_path, cfg, display_scenes=scenes)
    assert hero is not None and hero.title == "Second"


def test_closing_excerpt_preserves_multiple_paragraphs_and_alternatives(tmp_path: Path):
    _write_scene(
        tmp_path / "manuscript" / "ch01" / "01-dock.md",
        "---\ntitle: The Dock\nstatus: draft\n---\n\nFog clung to the pilings.\n\n<!-- TODO: Add dialogue -->\n",
    )
    _write_scene(
        tmp_path / "manuscript" / "ch01" / "02-office.md",
        "---\ntitle: Harbor Office\nstatus: draft\ngoal: Copy the ledger\nconflict: Footsteps outside\n---\n\n"
        + "First paragraph of the scene with enough words to establish the room and the cold lamp.\n\n"
        + "Second paragraph with **bold** words and a quiet knock at the door down the hall.\n\n"
        + "Third paragraph where Elena shuts the ledger before he sees the ink.\n",
    )
    _write_scene(
        tmp_path / "manuscript" / "ch01" / "03-pier.md",
        "---\ntitle: The Pier\nstatus: draft\n---\n\nRain hit the slate roof.\n",
    )
    cfg = Config.load(tmp_path)
    scenes = sort_scenes(filter_scenes(collect_scene_stats(tmp_path, cfg.manuscript_subdir), "all", cfg), "path", False)
    hero = scenes[1]

    excerpt = extract_closing_excerpt(hero)
    assert "\n\n" in excerpt
    assert "First paragraph" in excerpt
    assert "Third paragraph" in excerpt
    assert "**" not in excerpt

    alts = select_reentry_alternatives(scenes, [], cfg, exclude_path="ch01/02-office.md")
    alt_paths = [a["scene_path"] for a in alts]
    assert "ch01/02-office.md" not in alt_paths
    assert "ch01/01-dock.md" in alt_paths
    assert "ch01/03-pier.md" in alt_paths

    dash = build_dashboard(tmp_path, cfg)
    assert "Copy the ledger" in dash
    assert "Footsteps outside" in dash
    assert "Or jump elsewhere" in dash
    assert "The Pier" in dash
