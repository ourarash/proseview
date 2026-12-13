"""Tests for :mod:`proseview.goals`.

These are pure-function tests: we build synthetic ``HistoryRow`` lists and
``WorkingCopyDelta`` values, then assert velocity/streak/per-chapter math
matches the M2 specification.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proseview.config import Config  # noqa: E402
from proseview.goals import (  # noqa: E402
    compute_goals,
    rolling_velocity,
    writing_day_streak,
    writing_rhythm,
)
from proseview.history import HistoryRow, WorkingCopyDelta  # noqa: E402
from proseview.ledger import build_ledger  # noqa: E402


def _row(days_ago: int, total: int, chapters: int = 5,
         scenes: int = 10, sha: str | None = None) -> HistoryRow:
    d = date.today() - timedelta(days=days_ago)
    return HistoryRow(
        sha=sha or f"sha-{days_ago}",
        committed_at=f"{d.isoformat()}T12:00:00-07:00",
        total_words=total,
        scene_count=scenes,
        chapter_count=chapters,
        mattr=0.75, mtld=110.0,
        characters_active=(),
        tool_version="test",
    )


def test_rolling_velocity_averages_recent_deltas():
    history = [_row(7, 10_000), _row(0, 10_700)]
    # 700 words over a 7-day window == 100 words/day.
    v = rolling_velocity(history, WorkingCopyDelta(0, 0))
    assert v == 100.0


def test_rolling_velocity_includes_working_tree_today():
    history = [_row(7, 10_000)]
    # No commits today, but 350 words dirty in the tree.
    v = rolling_velocity(history, WorkingCopyDelta(350, 1))
    assert v == 50.0


def test_rolling_velocity_empty_history_and_no_delta_is_zero():
    assert rolling_velocity([], WorkingCopyDelta(0, 0)) == 0.0


def test_rolling_velocity_single_anchor_is_zero():
    history = [_row(2, 5_000)]
    # Only one anchor in the window and no working-tree delta => no slope.
    assert rolling_velocity(history, WorkingCopyDelta(0, 0)) == 0.0


def test_writing_day_streak_counts_consecutive_positive_days():
    history = [
        _row(5, 1_000),
        _row(4, 1_200),
        _row(3, 1_400),
        _row(2, 1_600),
        _row(1, 1_800),
    ]
    # No words today; streak ends yesterday.
    assert writing_day_streak(history, WorkingCopyDelta(0, 0)) == 5


def test_writing_day_streak_extends_when_working_tree_has_additions():
    history = [_row(2, 1_000), _row(1, 1_200)]
    assert writing_day_streak(history, WorkingCopyDelta(150, 1)) == 3


def test_writing_day_streak_stops_at_first_gap():
    # Missing yesterday breaks the streak; today's WC delta is the only day.
    history = [_row(3, 1_000), _row(2, 1_200)]
    assert writing_day_streak(history, WorkingCopyDelta(50, 1)) == 1


def test_writing_day_streak_is_zero_when_nothing_written():
    assert writing_day_streak([], WorkingCopyDelta(0, 0)) == 0


def test_compute_goals_populates_per_chapter_average():
    history = [_row(0, 20_000, chapters=4)]
    cfg = Config(target_words=80_000)
    goals = compute_goals(history, cfg, WorkingCopyDelta(0, 0))
    assert goals.per_chapter_target == 80_000 // 4
    assert goals.per_chapter_current == 20_000 // 4
    assert goals.head_total_words == 20_000
    assert goals.head_chapter_count == 4


def test_compute_goals_handles_zero_chapter_count():
    history = [_row(0, 0, chapters=0)]
    cfg = Config()
    goals = compute_goals(history, cfg, WorkingCopyDelta(0, 0))
    assert goals.per_chapter_target == 0
    assert goals.per_chapter_current == 0


def test_compute_goals_echoes_working_copy_delta_fields():
    history = [_row(1, 500)]
    cfg = Config()
    goals = compute_goals(history, cfg, WorkingCopyDelta(120, 2))
    assert goals.words_added_today == 120
    assert goals.scenes_touched_today == 2


def test_writing_day_streak_counts_days_a_scene_was_saved():
    """A day of revision with no commit still keeps the streak."""
    d = lambda n: (date.today() - timedelta(days=n)).isoformat()
    delta = WorkingCopyDelta(-300, 2, worked_days=frozenset({d(0), d(1), d(2)}))
    assert writing_day_streak([_row(10, 5_000)], delta) == 3


def test_rolling_velocity_reads_the_day_log_over_commits():
    d = lambda n: (date.today() - timedelta(days=n)).isoformat()
    delta = WorkingCopyDelta(0, 0, day_totals={d(7): 10_000, d(0): 10_700})
    assert rolling_velocity([_row(7, 9_000)], delta) == 100.0


def test_compute_goals_per_chapter_follows_the_files_on_disk():
    cfg = Config(target_words=80_000)
    goals = compute_goals([_row(1, 62_111, chapters=8)], cfg, WorkingCopyDelta(0, 0),
                          total_words=60_993, chapter_count=7)
    assert goals.per_chapter_current == 60_993 // 7
    assert goals.per_chapter_target == 80_000 // 7


def test_rolling_velocity_is_negative_for_a_week_of_cutting():
    history = [_row(7, 10_700), _row(0, 10_000)]
    assert rolling_velocity(history, WorkingCopyDelta(0, 0)) == -100.0


def test_writing_rhythm_groups_historic_streaks_and_daily_written_cut():
    today = date(2026, 12, 6)
    iso = lambda days_ago: (today - timedelta(days=days_ago)).isoformat()

    history = [
        HistoryRow("s1", f"{iso(12)}T12:00:00-07:00", 1_000, 2, 1, 0.75, 110.0, (), "test"),
        HistoryRow("s2", f"{iso(11)}T12:00:00-07:00", 1_400, 2, 1, 0.75, 110.0, (), "test"),
        HistoryRow("s3", f"{iso(10)}T12:00:00-07:00", 1_750, 2, 1, 0.75, 110.0, (), "test"),
    ]
    ledger = build_ledger(
        {"manuscript/ch01/01.md": "word " * 100},
        {"manuscript/ch01/01.md": "word " * 100 + "fresh " * 250},
        baseline_date=iso(1),
        baseline_kind="day",
    )
    delta = WorkingCopyDelta(
        words_added_today=250,
        scenes_touched_today=1,
        baseline_date=iso(1),
        worked_days=frozenset({iso(2), iso(1), iso(0)}),
        day_changes={
            iso(2): (400, 50),
            iso(1): (0, 220),  # revision-only day keeps the streak
        },
        ledger=ledger,
    )

    rhythm = writing_rhythm(history, delta, daily_target=500, today=today)
    assert rhythm["daily_target"] == 500
    assert rhythm["current_streak"] == 3
    assert rhythm["longest_streak"] == 3
    assert rhythm["active_days"] == 6

    streaks = rhythm["streaks"]
    assert len(streaks) == 2
    assert streaks[0] == {
        "start": iso(12), "end": iso(10), "days": 3,
        # The first commit is the baseline: its 1,000 words were not written that day.
        "written": 750, "cut": 0, "revision_days": 0, "current": False,
    }
    assert streaks[1] == {
        "start": iso(2), "end": iso(0), "days": 3,
        "written": 650, "cut": 270, "revision_days": 1, "current": True,
    }

    by_date = {d["date"]: d for d in rhythm["days"]}
    assert by_date[iso(12)]["source"] == "git"
    assert by_date[iso(11)]["source"] == "git"
    assert by_date[iso(1)]["source"] == "record"
    assert by_date[iso(0)]["source"] == "record"
    assert by_date[iso(1)]["revision_only"] is True
    assert by_date[iso(1)]["cut"] == 220
    assert by_date[iso(12)]["written"] == 0
    assert by_date[iso(12)]["revision_only"] is False
    assert by_date[iso(5)]["active"] is False
    assert by_date[iso(0)]["streak"] == 3
    assert by_date[iso(0)]["streak_day"] == 3


def test_writing_rhythm_empty_when_no_activity():
    rhythm = writing_rhythm([], WorkingCopyDelta(0, 0), today=date(2026, 12, 6))
    assert rhythm["active_days"] == 0
    assert rhythm["current_streak"] == 0
    assert rhythm["longest_streak"] == 0
    assert rhythm["days"] == []
    assert rhythm["streaks"] == []


def test_writing_rhythm_does_not_chart_the_first_total_as_written():
    """A book's first commit holds the whole manuscript; that is not a day's writing."""
    today = date(2026, 12, 6)
    history = [
        HistoryRow("s1", "2026-12-01T10:00:00+00:00", 60_000, 30, 10, 0.75, 110.0, (), "test"),
        HistoryRow("s2", "2026-12-02T10:00:00+00:00", 60_500, 30, 10, 0.75, 110.0, (), "test"),
        HistoryRow("s3", "2026-12-05T10:00:00+00:00", 59_800, 30, 10, 0.75, 110.0, (), "test"),
    ]
    rhythm = writing_rhythm(history, WorkingCopyDelta(0, 0), today=today)
    by_date = {d["date"]: d for d in rhythm["days"]}
    assert (by_date["2026-12-01"]["written"], by_date["2026-12-01"]["cut"]) == (0, 0)
    assert by_date["2026-12-01"]["revision_only"] is False
    assert (by_date["2026-12-02"]["written"], by_date["2026-12-02"]["cut"]) == (500, 0)
    assert (by_date["2026-12-05"]["written"], by_date["2026-12-05"]["cut"]) == (0, 700)
    assert max(d["written"] for d in rhythm["days"]) == 500
