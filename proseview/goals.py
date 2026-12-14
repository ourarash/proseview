"""Goals panel computations derived from the history rows.

Three metrics, per the Milestone 2 plan:
    - rolling seven-day velocity (avg net words/day)
    - consecutive writing-day streak (days the manuscript changed, from
      commits, the day log and scene modification dates)
    - per-chapter target vs current (``target_words / chapter_count``)

Everything here is pure: feed it history rows and a ``WorkingCopyDelta``, get
a :class:`Goals` back. That keeps the live banner cheap on a warm cache.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from .config import Config
from .history import HistoryRow, WorkingCopyDelta
from .ledger import Ledger


@dataclass(frozen=True)
class Goals:
    rolling_velocity: float
    streak_days: int
    per_chapter_target: int
    per_chapter_current: int
    words_added_today: int
    scenes_touched_today: int
    head_total_words: int
    head_chapter_count: int
    baseline_date: str = ""
    ledger: Ledger | None = None
    #: ``(date, total, net, since)`` for each day in the last week with a
    #: known total; *net* is measured from *since*, the day before it that has one.
    recent_days: tuple[tuple[str, int, int, str], ...] = ()
    #: Daily writing activity and historic streak runs for the Writing rhythm chart.
    rhythm: dict[str, object] = field(default_factory=dict)


def compute_goals(history: list[HistoryRow], cfg: Config,
                  delta: WorkingCopyDelta, *,
                  total_words: int | None = None,
                  chapter_count: int | None = None) -> Goals:
    """Pass *total_words* and *chapter_count* from the files on disk; without
    them the per-chapter figures fall back to the last commit."""
    velocity = rolling_velocity(history, delta)
    streak = writing_day_streak(history, delta)
    latest = history[-1] if history else None
    total = latest.total_words if latest else 0
    chapters = latest.chapter_count if latest and latest.chapter_count > 0 else 0
    if total_words is not None and chapter_count is not None:
        total, chapters = total_words, max(0, chapter_count)
    if chapters > 0:
        per_chapter_target = cfg.target_words // chapters
        per_chapter_current = total // chapters
    else:
        per_chapter_target = 0
        per_chapter_current = 0
    return Goals(
        rolling_velocity=velocity,
        streak_days=streak,
        per_chapter_target=per_chapter_target,
        per_chapter_current=per_chapter_current,
        words_added_today=delta.words_added_today,
        scenes_touched_today=delta.scenes_touched_today,
        head_total_words=total,
        head_chapter_count=chapters,
        baseline_date=delta.baseline_date,
        ledger=delta.ledger,
        recent_days=recent_days(history, delta),
        rhythm=writing_rhythm(history, delta, daily_target=cfg.daily_target),
    )


def recent_days(history: list[HistoryRow], delta: WorkingCopyDelta,
                days: int = 7) -> tuple[tuple[str, int, int, str], ...]:
    """The last week, a row per day with a known end-of-day total."""
    by_day = _last_total_by_day(history)
    by_day.update(delta.day_totals)
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    ordered = sorted(by_day.items())
    rows = []
    for i, (day, total) in enumerate(ordered):
        if day < cutoff or i == 0:
            continue
        since, before = ordered[i - 1]
        rows.append((day, total, total - before, since))
    return tuple(reversed(rows))


def rolling_velocity(history: list[HistoryRow], delta: WorkingCopyDelta,
                     days: int = 7) -> float:
    """Average net words-per-day over the last ``days`` calendar days.

    Uses last-commit-of-day totals as day anchors, overlaid by the day log's
    end-of-day totals, which include today's.
    Negative when more was cut than written. Falls back to 0.0 when there is
    no baseline to diff against.
    """
    if not history and delta.words_added_today <= 0:
        return 0.0

    by_day_total = _last_total_by_day(history)
    # The day log saw the files on disk, so it wins over a commit that day.
    by_day_total.update(delta.day_totals)
    today = date.today()
    today_iso = today.isoformat()

    # Without the day log, inject a synthetic "today" anchor from the working
    # tree when relevant.
    if today_iso not in delta.day_totals:
        if history:
            by_day_total[today_iso] = history[-1].total_words + delta.words_added_today
        elif delta.words_added_today > 0:
            by_day_total[today_iso] = delta.words_added_today

    cutoff = (today - timedelta(days=days)).isoformat()
    in_window = sorted((d, t) for d, t in by_day_total.items() if d >= cutoff)
    if len(in_window) < 2:
        return 0.0
    delta_words = in_window[-1][1] - in_window[0][1]
    # Signed: a week of cutting is a negative, and the ledger says where it went.
    return delta_words / days


def writing_day_streak(history: list[HistoryRow],
                       delta: WorkingCopyDelta,
                       *,
                       today: date | None = None) -> int:
    """Consecutive calendar days ending today (or yesterday) on which the
    manuscript changed.

    A day counts when (a) a commit that day increased ``total_words`` above
    the previous committed total, (b) the day log or a scene's modification
    date says a scene was saved that day, or (c) today has words or saved
    scenes. Cutting is work too, so a day of revision keeps the streak. The
    walk stops at the first gap.
    """
    positive_days = _positive_delta_days(history) | set(delta.worked_days)
    today_d = today or date.today()
    streak = 0
    if (delta.words_added_today > 0 or delta.scenes_touched_today > 0
            or today_d.isoformat() in delta.worked_days):
        streak += 1
    # Walk back from yesterday. Today in committed history is rare (most
    # writers aren't committing mid-session), so yesterday is the right
    # starting point regardless of whether the working tree has adds.
    check = today_d - timedelta(days=1)
    while check.isoformat() in positive_days:
        streak += 1
        check -= timedelta(days=1)
    return streak


def days_since_last_active(
    rhythm: dict[str, object] | None,
    *,
    today: date | None = None,
) -> tuple[int | None, str]:
    """Return ``(days_away, last_active_iso)`` from the last active day in *rhythm*.

    Uses ``rhythm["days"]`` rather than ``baseline_date`` so read-only visits
    do not mask a multi-day writing break. Returns ``(None, "")`` when no
    active writing or revision day is recorded.
    """
    if not isinstance(rhythm, dict):
        return None, ""
    days = rhythm.get("days")
    if not isinstance(days, list):
        return None, ""
    today_d = today or date.today()
    today_iso = today_d.isoformat()
    last_iso = ""
    for entry in days:
        if not isinstance(entry, dict) or not entry.get("active"):
            continue
        iso = str(entry.get("date") or "")
        if iso and iso <= today_iso and _valid_iso_day(iso) is not None and iso > last_iso:
            last_iso = iso
    if not last_iso:
        return None, ""
    parsed = _valid_iso_day(last_iso)
    if parsed is None:
        return None, ""
    return max(0, (today_d - parsed).days), last_iso


def _valid_iso_day(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def writing_rhythm(
    history: list[HistoryRow],
    delta: WorkingCopyDelta,
    *,
    daily_target: int = 0,
    today: date | None = None,
    max_days: int = 400,
) -> dict[str, object]:
    """Daily written/cut activity and historic streak runs for the Overview bar chart."""
    today_d = today or date.today()
    today_iso = today_d.isoformat()
    yesterday_iso = (today_d - timedelta(days=1)).isoformat()

    commit_totals = _last_total_by_day(history)
    positive_commit_days = _positive_delta_days(history)
    worked_days = {d for d in delta.worked_days if d <= today_iso and _valid_iso_day(d) is not None}

    by_day_total = {d: t for d, t in commit_totals.items() if d <= today_iso and _valid_iso_day(d) is not None}
    for d, total in delta.day_totals.items():
        if d <= today_iso and _valid_iso_day(d) is not None:
            by_day_total[d] = total

    # The first known total is a baseline, not a day's writing: measured from
    # zero it would chart the whole manuscript as written that day.
    fallback_wc: dict[str, tuple[int, int]] = {}
    prev_total: int | None = None
    for d in sorted(by_day_total):
        net = 0 if prev_total is None else by_day_total[d] - prev_total
        fallback_wc[d] = (max(0, net), max(0, -net))
        prev_total = by_day_total[d]
    baseline_day = min(by_day_total) if by_day_total else ""

    day_changes = {
        d: (max(0, int(pair[0])), max(0, int(pair[1])))
        for d, pair in delta.day_changes.items()
        if d < today_iso and _valid_iso_day(d) is not None
    }

    active_set: set[str] = {d for d in (positive_commit_days | worked_days) if d <= today_iso and _valid_iso_day(d) is not None}
    for d, (written, cut) in day_changes.items():
        if written > 0 or cut > 0:
            active_set.add(d)

    today_active = (
        delta.words_added_today > 0
        or delta.scenes_touched_today > 0
        or today_iso in worked_days
        or (delta.ledger is not None and (delta.ledger.written > 0 or delta.ledger.cut > 0))
    )
    if today_active:
        active_set.add(today_iso)
    else:
        active_set.discard(today_iso)

    def _counts_for(day_iso: str) -> tuple[int, int]:
        if day_iso == today_iso:
            if delta.ledger is not None:
                return max(0, delta.ledger.written), max(0, delta.ledger.cut)
            return max(0, delta.words_added_today), max(0, -delta.words_added_today)
        if day_iso in day_changes:
            return day_changes[day_iso]
        return fallback_wc.get(day_iso, (0, 0))

    def _revision_only(day_iso: str, written: int) -> bool:
        # The baseline day's words are unknown, not zero: it was no revision day.
        unknown = day_iso == baseline_day and day_iso != today_iso and day_iso not in day_changes
        return written == 0 and not unknown

    # Build chronological streak runs across all known active days.
    streaks: list[dict[str, object]] = []
    streak_info_by_day: dict[str, tuple[int, int]] = {}
    sorted_active = sorted(active_set)
    run_days: list[str] = []

    def _flush_run(days_in_run: list[str]) -> None:
        if not days_in_run:
            return
        written_sum = 0
        cut_sum = 0
        rev_days = 0
        length = len(days_in_run)
        for idx, iso in enumerate(days_in_run, start=1):
            w, c = _counts_for(iso)
            written_sum += w
            cut_sum += c
            if _revision_only(iso, w):
                rev_days += 1
            streak_info_by_day[iso] = (length, idx)
        streaks.append({
            "start": days_in_run[0],
            "end": days_in_run[-1],
            "days": length,
            "written": written_sum,
            "cut": cut_sum,
            "revision_days": rev_days,
            "current": days_in_run[-1] in (today_iso, yesterday_iso),
        })

    prev_d: date | None = None
    for iso in sorted_active:
        cur_d = _valid_iso_day(iso)
        if cur_d is None:
            continue
        if prev_d is None or cur_d == prev_d + timedelta(days=1):
            run_days.append(iso)
        else:
            _flush_run(run_days)
            run_days = [iso]
        prev_d = cur_d
    _flush_run(run_days)

    current_streak = writing_day_streak(history, delta, today=today_d)
    longest_streak = max((int(s["days"]) for s in streaks), default=0)

    known_dates = active_set | set(by_day_total) | set(day_changes)
    days_list: list[dict[str, object]] = []
    if known_dates:
        earliest_d = min(_valid_iso_day(d) for d in known_dates if _valid_iso_day(d) is not None)
        floor_d = today_d - timedelta(days=max(1, max_days) - 1)
        min_span_d = today_d - timedelta(days=13)
        start_d = max(min(earliest_d, min_span_d), floor_d)
        cursor = start_d
        while cursor <= today_d:
            iso = cursor.isoformat()
            is_active = iso in active_set
            w, c = _counts_for(iso) if (is_active or iso in by_day_total or iso in day_changes) else (0, 0)
            s_len, s_pos = streak_info_by_day.get(iso, (0, 0))
            if iso == today_iso:
                src = "record" if (
                    delta.ledger is not None
                    or iso in delta.worked_days
                    or iso in delta.day_totals
                    or iso not in commit_totals
                ) else "git"
            elif iso in day_changes or iso in delta.day_totals or iso in worked_days:
                src = "record"
            elif iso in commit_totals:
                src = "git"
            else:
                src = "record"
            days_list.append({
                "date": iso,
                "written": w,
                "cut": c,
                "active": is_active,
                "revision_only": is_active and _revision_only(iso, w),
                "streak": s_len,
                "streak_day": s_pos,
                "source": src,
            })
            cursor += timedelta(days=1)

    ledger_days = sorted(day_changes)
    record_since = ledger_days[0] if ledger_days else (today_iso if delta.ledger is not None else "")
    has_commits_before = bool(commit_totals and (not record_since or min(commit_totals) < record_since))

    return {
        "daily_target": max(0, int(daily_target)),
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "active_days": len(active_set),
        "record_since": record_since,
        "has_commits_before": has_commits_before,
        "days": days_list,
        "streaks": streaks,
    }


def _last_total_by_day(history: list[HistoryRow]) -> dict[str, int]:
    by_day: dict[str, int] = {}
    for row in sorted(history, key=lambda r: r.committed_at):
        by_day[row.committed_at[:10]] = row.total_words
    return by_day


def _positive_delta_days(history: list[HistoryRow]) -> set[str]:
    sorted_hist = sorted(history, key=lambda r: r.committed_at)
    positive: set[str] = set()
    prev_total = 0
    # Last-of-day totals drive the signal, matching the velocity anchor choice.
    last_of_day: dict[str, int] = {}
    for row in sorted_hist:
        last_of_day[row.committed_at[:10]] = row.total_words
    for d in sorted(last_of_day):
        if last_of_day[d] > prev_total:
            positive.add(d)
        prev_total = last_of_day[d]
    return positive
