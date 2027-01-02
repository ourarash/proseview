"""HTML dashboard generator.

Public entry: :func:`build_dashboard`. Takes a repo root and a
:class:`~proseview.config.Config`, returns the single-file HTML string that
``.proseview/stats.html`` is written from.

The dashboard is emitted as one self-contained HTML file, but the source is
split into a Jinja template plus inlined CSS and JavaScript assets under
``proseview/templates/``.
"""

from __future__ import annotations

import dataclasses
import hashlib
import html
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .callouts import GITHUB_TYPES, screen_colours, screen_css
from .config import GENRE_LABELS, Config, lexical_bands
from .editor import build_url as _editor_url, label as _editor_label
from .goals import Goals, compute_goals, days_since_last_active
from .highlights import (
    PASS_NAMES,
    SENTENCE_BUCKETS,
    compute_scene_highlights,
    echo_count,
    sentence_buckets,
    sentence_lengths,
)
from .history import HistoryRow, load_history, revision_heatmap_data, working_copy_delta
from .lexical import (
    FILTER_VERBS,
    build_content_stopwords,
    calculate_lexical_stats,
    lexical_tokens,
    prose_only,
    text_dialogue_spans,
    top_repeated_content_words,
)
from .reentry import (
    _clean_scene_path,
    extract_closing_excerpt,
    extract_last_breadcrumb,
    format_chapter_label,
    get_cached_reentry_state,
    scene_job_line,
    select_hero_scene,
)
from .repo import (
    build_repository_tree, build_sidebar_tree, build_tree, managed_repository_roots,
    protected_repository_paths, read_repo_text, recent_changes, repository_path_warnings,
)
from .story import resolve_label_catalog, story_payload
from .scenes import (
    BaselineStats,
    SceneStats,
    collect_scene_stats,
    extract_scene_text,
    resolve_manuscript_dir,
    split_frontmatter,
    filter_scenes,
    goal_position,
    revision_signal,
    scene_is_outlier,
    scene_mattr_median,
    scene_mtld_median,
    scene_severity,
    manuscript_missing,
    sort_scenes,
)

TEMPLATE_DIR = Path(__file__).with_name("templates")


@lru_cache(maxsize=1)
def _template_env() -> Environment:
    return Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        autoescape=select_autoescape(enabled_extensions=("html", "xml", "j2")),
        keep_trailing_newline=True,
    )


@lru_cache(maxsize=None)
def _load_asset(relative_path: str) -> str:
    return (TEMPLATE_DIR / relative_path).read_text(encoding="utf-8")


_CSS_LAYOUT_RE = re.compile(
    r"""/\*[\s\S]*?\*/|"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|(?P<indent>^[ \t]+)""",
    re.MULTILINE,
)
_CSS_INCLUDE_RE = re.compile(r"^/\* @include (styles/[a-z][a-z0-9-]*\.css) \*/\n", re.MULTILINE)


def _without_css_indent(css: str) -> str:
    """Drop line indentation while preserving quoted values and comments."""
    return _CSS_LAYOUT_RE.sub(lambda match: "" if match.lastgroup == "indent" else match.group(), css)


def _load_app_css() -> str:
    """Expand the app stylesheet in place, then append image styles and themes.

    The include markers in ``assets/app.css`` place each feature stylesheet
    in the cascade. Themes follow in lexical order so their ``[data-theme]``
    blocks override the defaults.
    """
    app_css = _CSS_INCLUDE_RE.sub(lambda match: _load_asset(f"assets/{match[1]}"), _load_asset("assets/app.css"))
    parts = [app_css]
    if (TEMPLATE_DIR / "assets" / "scene-image.css").is_file():
        parts.append(_load_asset("assets/scene-image.css"))
    themes_dir = TEMPLATE_DIR / "assets" / "themes"
    if themes_dir.is_dir():
        for path in sorted(themes_dir.glob("*.css")):
            parts.append(_load_asset(f"assets/themes/{path.name}"))
    return _without_css_indent("\n".join(parts))


# Features served from ``assets/lazy/`` and loaded on first use. A static copy
# of the book has no server to fetch them from, so it carries these inline.
STATIC_INLINE_LAZY_JS = ("assets/lazy/beatmap.js", "assets/lazy/export.js", "assets/lazy/highlight-card.js",
                         "assets/lazy/around-book.js", "assets/lazy/word-stats-bar.js")


def _load_app_js(*, static_snapshot: bool = False) -> str:
    """Concatenate ``templates/assets/js/*.js`` in lexical order.

    The front-end is split into topical files for readability but emitted
    as one ``<script>`` block so the runtime is identical to the legacy
    single-file form (no module boundaries, all top-level functions
    hoisted into the same scope). Each file is fetched via ``_load_asset``
    so ``_load_asset.cache_clear()`` invalidates them all at once.
    """
    js_dir = TEMPLATE_DIR / "assets" / "js"
    if not js_dir.is_dir():
        return _load_asset("assets/app.js")
    rel_paths = sorted(p.relative_to(TEMPLATE_DIR).as_posix() for p in js_dir.glob("*.js"))
    from .craft import craft_guides
    from .reviews import review_guides
    if static_snapshot:
        rel_paths += list(STATIC_INLINE_LAZY_JS)
    return "\n".join(
        _load_asset(rel).replace("__PROSEVIEW_CRAFT_GUIDES__", _js_json(craft_guides()), 1)
        .replace("__PROSEVIEW_REVIEW_GUIDES__", _js_json(review_guides()), 1)
        if rel.endswith("/67-craft-guides.js") else _load_asset(rel)
        for rel in rel_paths
    )


def _render_template(name: str, **context: object) -> str:
    return _template_env().get_template(name).render(**context)


def info_tip(text: str) -> str:
    """A small "i" that shows *text* on hover or keyboard focus.

    For what a number measures: one quiet mark beside the label instead of a
    paragraph under it.
    """
    escaped = html.escape(text, quote=True)
    # The bubble shows each line as a paragraph and "- " lines as bullets;
    # a screen reader hears the same words as one line.
    spoken = html.escape(_tip_plain(text), quote=True)
    escaped = escaped.replace("\n", "&#10;")
    return f'<span class="info-tip" tabindex="0" role="img" aria-label="{spoken}" data-tip="{escaped}">i</span>'


def _tip_plain(text: str) -> str:
    """A tip's words on one line: bullets become sentences."""
    lines = [line.strip().removeprefix("- ") for line in str(text).split("\n") if line.strip()]
    return " ".join(line if line[-1:] in ".!?:)" else line + "." for line in lines)


def _signed(n: int) -> str:
    """``+250``, ``\u22121,118`` or ``0``."""
    if n == 0:
        return "0"
    return f"{n:+,}".replace("-", "\u2212")


def _short_date(iso: str) -> str:
    try:
        moment = date.fromisoformat(iso)
    except ValueError:
        return iso
    return moment.strftime("%b ") + str(moment.day)


def _stat(label: str, tip: str, value: str, sub: str = "") -> str:
    sub_html = f'<span class="progress-stat-sub">{sub}</span>' if sub else ""
    return (
        '<div class="progress-stat">'
        f'<span class="progress-stat-label">{html.escape(label)}{info_tip(tip)}</span>'
        f'<span class="progress-stat-value">{value}</span>{sub_html}'
        "</div>"
    )


def _writing_rhythm_html(goals: Goals | None) -> str:
    """The Writing rhythm charts: daily writing and historic streaks."""
    rhythm_html = ""
    rhythm = goals.rhythm if goals is not None else None
    if isinstance(rhythm, dict) and rhythm.get("active_days"):
        cur_s = int(rhythm.get("current_streak") or 0)
        best_s = int(rhythm.get("longest_streak") or 0)
        act_d = int(rhythm.get("active_days") or 0)
        streak_runs = rhythm.get("streaks")
        run_count = len(streak_runs) if isinstance(streak_runs, list) else 0
        daily_tip = (
            "Words written and cut each day.\n"
            "- Added words rise above zero; cut words fall below.\n"
            "- The daily goal counts net growth: added minus cut.\n"
            "- Revision days still keep your streak."
        )
        streaks_tip = (
            "Every consecutive streak of writing or revision days across the book, "
            "ordered chronologically."
        )
        daily_summary = f"{act_d} active {'day' if act_d == 1 else 'days'}"
        streaks_summary = (
            f"Current {cur_s} {'day' if cur_s == 1 else 'days'} &middot; "
            f"Longest {best_s} {'day' if best_s == 1 else 'days'} &middot; "
            f"{run_count} {'streak' if run_count == 1 else 'streaks'}"
        )
        rhythm_html = (
            '<div class="progress-rhythm">'
            '<div class="progress-rhythm-top">'
            '<h3 id="writingRhythmSectionTitle" class="progress-rhythm-section-title">Writing rhythm</h3>'
            '<div class="progress-rhythm-controls">'
            '<div class="scene-view-switch" role="group" aria-label="Writing rhythm chart">'
            '<button type="button" class="scene-view-btn is-active" id="rhythmViewDailyBtn" onclick="setWritingRhythmView(\'daily\')" aria-pressed="true">Daily</button>'
            '<button type="button" class="scene-view-btn" id="rhythmViewStreaksBtn" onclick="setWritingRhythmView(\'streaks\')" aria-pressed="false">Streaks</button>'
            '</div>'
            '<label class="sr-only" for="writingRhythmRange">Time range</label>'
            '<select id="writingRhythmRange" class="issue-filter" onchange="setWritingRhythmRange(this.value)">'
            '<option value="7">Last 7 days</option>'
            '<option value="30" selected>Last 30 days</option>'
            '<option value="90">Last 90 days</option>'
            '<option value="all">All history</option>'
            '</select>'
            '</div>'
            '</div>'
            '<div class="progress-rhythm-stage">'
            '<figure id="writingRhythmPanelDaily" class="progress-rhythm-panel chart-figure" aria-labelledby="writingRhythmTitle">'
            '<div class="progress-rhythm-head">'
            '<div class="progress-rhythm-heading">'
            f'<h4 id="writingRhythmTitle" class="progress-rhythm-title">Daily writing{info_tip(daily_tip)}</h4>'
            f'<p id="writingRhythmSummary" class="section-note progress-rhythm-summary">{daily_summary}</p>'
            '</div>'
            '<span id="writingRhythmGoalKey" class="progress-rhythm-goal-key" hidden>'
            '<span class="progress-rhythm-goal-dash" aria-hidden="true"></span>'
            '<span id="writingRhythmGoalText"></span>'
            '</span>'
            '</div>'
            '<div class="chart-frame progress-rhythm-frame"><canvas id="writingRhythmChart" aria-hidden="true"></canvas></div>'
            '<div class="chart-data"></div>'
            '</figure>'
            '<figure id="writingRhythmPanelStreaks" class="progress-rhythm-panel chart-figure" aria-labelledby="writingStreaksTitle" hidden>'
            '<div class="progress-rhythm-head">'
            '<div class="progress-rhythm-heading">'
            f'<h4 id="writingStreaksTitle" class="progress-rhythm-title">Historic streaks{info_tip(streaks_tip)}</h4>'
            f'<p id="writingStreaksSummary" class="section-note progress-rhythm-summary">{streaks_summary}</p>'
            '</div>'
            '</div>'
            '<div class="chart-frame progress-rhythm-frame"><canvas id="writingStreaksChart" aria-hidden="true"></canvas><p id="writingStreaksEmpty" class="story-empty chart-empty" hidden>No streaks in this window yet.</p></div>'
            '<div class="chart-data"></div>'
            '</figure>'
            '</div>'
            '<p id="writingRhythmNote" class="progress-rhythm-note"></p>'
            '</div>'
        )
    return rhythm_html


def _render_rhythm_card(goals: Goals | None) -> str:
    """Kept for callers that render Writing rhythm standalone; Overview embeds it in Progress."""
    inner = _writing_rhythm_html(goals)
    if not inner:
        return ""
    return f'<section id="writingRhythmCard" class="card rhythm-card" aria-labelledby="writingRhythmSectionTitle">{inner}</section>'


def _recent_jump_rows(
    entries: list[dict[str, object]],
    titles: dict[str, str] | None = None,
    exclude: set[str] | None = None,
) -> list[str]:
    """Rows for the files changed in the last 7 days: scenes by title first,
    then other files by path. Scenes in *exclude* are left out.
    """
    titles = titles or {}
    exclude = exclude or set()
    scene_rows: list[str] = []
    file_rows: list[str] = []
    for entry in entries[:20]:
        path = str(entry["path"])
        scene_path = str(entry.get("scene_path") or "")
        is_scene = bool(entry.get("is_scene") and scene_path)
        if is_scene and scene_path in exclude:
            continue
        if is_scene:
            data_attr = f'data-scene-path="{_html_esc(scene_path)}"'
            onclick = "openSceneModal(this.dataset.scenePath)"
            name = titles.get(scene_path) or Path(scene_path).stem
            chapter = format_chapter_label(Path(scene_path).parent.name)
            if chapter and not _only_repeats_title(chapter, name):
                name = f"{chapter} · {name}"
        else:
            data_attr = f'data-repo-path="{_html_esc(path)}"'
            onclick = "previewRepoFile(this.dataset.repoPath)"
            name = path
        when = _recent_when(str(entry.get("modified_at") or ""))
        uncommitted = bool(entry.get("uncommitted"))
        mark = (
            '<span class="recent-uncommitted-dot" title="Changed since your last commit">'
            '<span class="sr-only">not committed</span></span>'
            if uncommitted else ""
        )
        row = (
            f'<li class="reentry-also-row is-changed{" is-file" if not is_scene else ""}">'
            f'<button type="button" class="reentry-quick-link recent-file-link" {data_attr} onclick="{onclick}" '
            f'title="Open {_html_esc(path)}">{_html_esc(name)}</button>'
            f'<span class="reentry-quick-meta">{mark}{_html_esc(when)}</span></li>'
        )
        (scene_rows if is_scene else file_rows).append(row)
    return scene_rows + file_rows


def _today_label(goals: Goals) -> str:
    """What the Overview's "Today" figure is called: the same tests as
    ``_render_progress_card``, so the word stats bar names it the same way."""
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    kind = goals.ledger.baseline_kind if goals.ledger is not None else "commit"
    since = _short_date(goals.baseline_date) if goals.baseline_date else ""
    if goals.baseline_date == date.today().isoformat():
        return "Today"
    if kind == "commit" and since:
        return f"Since {since} (last commit)"
    if goals.baseline_date and goals.baseline_date < yesterday:
        return f"Since {since}"
    return "Today"


def _word_stats_payload(cfg: Config, goals: Goals | None) -> dict[str, object]:
    """The goals the word stats bar shows beside a scene's counts."""
    payload: dict[str, object] = {"target_words": cfg.target_words, "daily_target": cfg.daily_target}
    if goals is not None:
        payload["today"] = goals.words_added_today
        label = _today_label(goals)
        if label != "Today":
            payload["today_label"] = label
    return payload


def _render_where_next(rows: list[str], shown: int = 6) -> str:
    """Where to go next: what changed this week, the first few in view and
    the rest one click away."""
    if not rows:
        return ""
    head, rest = rows[:shown], rows[shown:]
    more = (
        f'<details class="recent-all reentry-also-more"><summary>Show {len(rest)} more</summary>'
        f'<ul class="reentry-also-list">{"".join(rest)}</ul></details>'
        if rest else ""
    )
    return (
        '<div class="reentry-also" aria-labelledby="reentryAlsoTitle">'
        '<p id="reentryAlsoTitle" class="reentry-also-title">Where next</p>'
        f'<ul class="reentry-also-list">{"".join(head)}</ul>{more}'
        "</div>"
    )


def _render_progress_card(
    goals: Goals | None,
    cfg: Config,
    *,
    total_words: int,
    scene_count: int,
    include_rhythm: bool = True,
    recent_files_html: str = "",
) -> str:
    """The Overview's one summary: words against the goal, then today, pace
    and finish in a single row. Every figure carries an "i" saying what it
    measures. Without git history the row keeps only what needs none.
    """
    target = cfg.target_words
    daily = cfg.daily_target
    percent = (total_words / target * 100) if target else 0.0
    words_left = max(0, target - total_words)
    minutes = math.ceil(total_words / 250)
    reading = f"{minutes // 60}h {minutes % 60}m" if minutes >= 60 else f"{minutes}m"
    total_tip = (
        "Words of prose in your scenes. Frontmatter, headings and TODO or NOTE comments "
        "don't count."
    )

    stats: list[str] = []
    today_label = "Today"
    opener = "record"
    if goals is not None:
        # After two or more days away, leave out the figures that only read
        # as zeros; the re-entry card above says welcome back instead.
        days_away, _last_active_iso = days_since_last_active(goals.rhythm)
        returning = (
            days_away is not None
            and days_away >= 2
            and goals.streak_days == 0
            and goals.scenes_touched_today == 0
        )
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        kind = goals.ledger.baseline_kind if goals.ledger is not None else "commit"
        since = _short_date(goals.baseline_date) if goals.baseline_date else ""
        # Say what the number is measured against: Proseview's own record of
        # yesterday, an older day it saw, or (before it has a record) a commit.
        if goals.baseline_date == date.today().isoformat():
            # A book first opened or first committed today: what was there
            # is where today starts.
            today_tip = ("Net words today: written minus cut.\n"
                         "- Proseview first saw this book today, so what was there is the starting point.")
            if kind == "commit":
                opener = "git"
        elif kind == "commit" and since:
            today_label = f"Since {since} (last commit)"
            opener = "git"
            today_tip = (
                f"Net words since your last commit, on {since}: written minus cut.\n"
                "- Proseview has no copy of your book from before today yet.\n"
                "- From tomorrow this counts today alone."
            )
        elif goals.baseline_date and goals.baseline_date < yesterday:
            today_label = f"Since {since}"
            today_tip = (
                f"Net words since {since}, the last day Proseview saw your book: written minus cut.\n"
                "- It wasn't running in between, so those days count together."
            )
        else:
            today_tip = ("Net words today: written minus cut.\n"
                         "- Against Proseview's copy from the end of yesterday.")
        today_value = _signed(goals.words_added_today)
        today_tip += "\n- Click the number to see what was written and cut, scene by scene."
        today_value = (
            f'<button type="button" class="banner-ledger-btn" onclick="openLedger(\'{opener}\')" '
            f'title="What was written and cut">{today_value}</button>'
        )
        stats.append(_stat(today_label, today_tip, today_value))
        if not returning:
            stats.append(_stat(
                "Words a day",
                "Words added per day over the last 7 days, net of cuts, so a week of revision "
                "reads negative. \u201cWhat changed\u201d shows what was written and cut.",
                _signed(round(goals.rolling_velocity)),
                f"last 7 days &middot; goal {daily:,}",
            ))
            stats.append(_stat(
                "Writing streak",
                "Days in a row, up to today or yesterday, on which a scene was saved or committed.",
                f"{goals.streak_days} {'day' if goals.streak_days == 1 else 'days'}",
            ))
            stats.append(_stat(
                "Scenes changed today",
                "Scenes whose file was saved today, plus scenes in today's commits.",
                f"{goals.scenes_touched_today}",
            ))
        stats.append(_stat(
            "Words per chapter",
            f"Your words divided by your {goals.head_chapter_count} chapters. The goal spreads "
            f"the book goal of {target:,} evenly over them.",
            f"{goals.per_chapter_current:,}",
            f"goal {goals.per_chapter_target:,}",
        ))
    if words_left == 0 and target:
        stats.append(_stat("Book goal", f"The manuscript has reached your goal of {target:,} words.", "Reached"))
    elif daily:
        days = math.ceil(words_left / daily)
        stats.append(_stat(
            "To finish",
            f"{words_left:,} words to go, at your daily goal of {daily:,} words. "
            "This is a plan, not a forecast. Change the goals in Settings.",
            f"{days:,} {'day' if days == 1 else 'days'}",
            f"at {daily:,} a day",
        ))

    ledger_btn = (
        f'<button type="button" class="ledger-open-btn" onclick="openLedger(\'{opener}\')" '
        'title="Words written and cut, scene by scene">What changed</button>'
        if goals is not None else ""
    )
    rhythm_html = _writing_rhythm_html(goals) if include_rhythm else ""
    return f"""<section class="card progress-card" aria-labelledby="progressTitle">
        <div class="progress-head">
            <h2 id="progressTitle" class="card-title">Progress</h2>{ledger_btn}
        </div>
        <p class="progress-words"><span class="progress-big">{total_words:,}</span>
            <span class="progress-of">of <button type="button" class="goal-link" onclick="showTab('settings')" title="Change the goal in Settings">{target:,}</button> words{info_tip(total_tip)}</span></p>
        <div class="progress-bar" role="progressbar" aria-label="Book goal" aria-valuemin="0" aria-valuemax="100" aria-valuenow="{min(100, round(percent))}"><span style="width:{min(100, percent):.1f}%"></span></div>
        <p class="progress-caption">{percent:.0f}% of your goal &middot; {scene_count:,} {'scene' if scene_count == 1 else 'scenes'} &middot; about {reading} to read</p>
        {'<div class="progress-stats">' + "".join(stats) + "</div>" if stats else ""}
        {rhythm_html}
        {recent_files_html}
    </section>"""


def character_name_from_file(path: Path) -> str:
    """The character's name, preferring what the file declares.

    A character file usually carries ``name: White Rabbit`` in frontmatter.
    Deriving the name from the filename instead gave ``White-rabbit``, which
    matches nothing in the prose -- so multi-word characters were silently
    absent from presence and co-occurrence, and the charts came back empty
    without saying why.
    """
    try:
        head = read_repo_text(path)[:400]
    except OSError:
        head = ""
    match = re.search(r"^name:\s*(.+?)\s*$", head, re.M)
    if match:
        declared = match.group(1).strip().strip("\"'")
        if declared:
            return declared
    return path.stem.replace("-", " ").replace("_", " ").title()


def scene_cast(scene: SceneStats, names: list[str]) -> set[str]:
    """Which of *names* are in *scene*.

    A scene's ``characters:`` list says who is in it; without one, a name in
    the prose stands in. ``pov:`` always counts. Counting mentions instead hid
    the narrator of a first-person book, whose name the prose hardly says.
    """
    fm = scene.frontmatter if isinstance(scene.frontmatter, dict) else {}

    def listed(key: str) -> str:
        value = fm.get(key)
        if isinstance(value, (list, tuple)):
            return "\n".join(str(item) for item in value if item is not None)
        return "" if value is None else str(value)

    characters = listed("characters")
    haystack = (characters if characters.strip() else scene.text) + "\n" + listed("pov")
    return {
        name for name in names
        if re.search(rf"\b{re.escape(name)}\b", haystack, re.IGNORECASE)
    }


def _collect_tree_file_paths(nodes: list[dict[str, object]]) -> set[str]:
    found: set[str] = set()
    for node in nodes:
        if node.get("is_file") and isinstance(node.get("path"), str):
            found.add(node["path"])
        elif node.get("children"):
            found.update(_collect_tree_file_paths(node["children"]))  # type: ignore[arg-type]
    return found


def _obsidian_index_for_dashboard(
    root: Path,
    *,
    allowed_paths: set[str] | None = None,
) -> dict[str, object]:
    """Compact vault name and alias index for Obsidian link resolution."""
    from .obsidian import build_vault_index, compact_vault_index

    return compact_vault_index(build_vault_index(root, allowed_paths=allowed_paths))


def _without_bodies(nodes: list[dict[str, object]]) -> list[dict[str, object]]:
    """The file tree without each file's text; ``body_omitted`` marks where it was."""
    out = []
    for node in nodes:
        if isinstance(node.get("body"), str):
            node = {**node, "body": None, "body_omitted": True}
        elif node.get("children"):
            node = {**node, "children": _without_bodies(node["children"])}  # type: ignore[arg-type]
        out.append(node)
    return out


def _js_json(data: object) -> str:
    """Return a JS expression ``JSON.parse('...')`` that evaluates to *data*.

    Embedding large data as JS object literals causes V8's recursive-descent
    parser to exhaust the JS call stack (RangeError). JSON.parse() is
    implemented in C++ and uses no JS stack depth, so this is the safe way to
    inline large JSON payloads in a <script> tag.

    Escaping applied to the inner string literal:
      1. ``</`` → ``<\\/`` so the HTML parser never sees ``</script>``
      2. ``\\`` → ``\\\\`` so the JS string parser doesn't consume the
         backslashes that JSON.parse needs
      3. ``'`` → ``\\'`` so the single-quoted JS string stays well-formed
    """
    s = json.dumps(data, ensure_ascii=True)
    s = s.replace("</", "<\\/")
    s = s.replace("\\", "\\\\")
    s = s.replace("'", "\\'")
    return f"JSON.parse('{s}')"


def _html_esc(s: str) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _recent_when(iso: str) -> str:
    """``today 18:07``, ``yesterday 09:12`` or ``Oct 3`` for a modification time."""
    try:
        moment = datetime.fromisoformat(iso)
    except ValueError:
        return ""
    days = (datetime.now(moment.tzinfo).date() - moment.date()).days
    if days == 0:
        return "today " + moment.strftime("%H:%M")
    if days == 1:
        return "yesterday " + moment.strftime("%H:%M")
    return moment.strftime("%b ") + str(moment.day)


_ICON_SPARK = (
    '<svg class="reentry-icon" viewBox="0 0 24 24" width="15" height="15" aria-hidden="true" fill="none" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 15l.7 1.8 1.8.7-1.8.7L19 20l-.7-1.8-1.8-.7 1.8-.7z"/></svg>'
)
_ICON_NOTE = (
    '<svg class="reentry-icon" viewBox="0 0 24 24" width="15" height="15" aria-hidden="true" fill="none" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M4 4h16v11l-5 5H4z"/><path d="M15 20v-5h5"/><path d="M8 9h8M8 13h5"/></svg>'
)
_ICON_CLOCK = (
    '<svg class="reentry-icon" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" fill="none" '
    'stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>'
)


def _render_reentry_brief_html(brief: dict[str, object]) -> str:
    """The re-entry brief panel: where the story stands, where to start, and
    next-beat ideas the writer can carry into the editor."""
    where = str(brief.get("where_you_are") or "").strip()
    start_here = str(brief.get("start_here") or "").strip()
    sparks = brief.get("sparks") if isinstance(brief.get("sparks"), list) else []
    push = brief.get("grounded_push") if isinstance(brief.get("grounded_push"), dict) else None

    blocks: list[str] = []
    if where:
        blocks.append(
            '<div class="reentry-brief-block reentry-brief-where">'
            '<h4 class="reentry-brief-label">Where you are</h4>'
            f"<p>{_html_esc(where)}</p>"
            "</div>"
        )
    if start_here:
        blocks.append(
            '<div class="reentry-brief-block reentry-start-here">'
            '<h4 class="reentry-brief-label">Start here</h4>'
            f"<p>{_html_esc(start_here)}</p>"
            "</div>"
        )
    spark_buttons: list[str] = []
    for idx, item in enumerate(sparks[:3]):
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or f"Option {idx + 1}").strip()
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        spark_buttons.append(
            '<button type="button" class="reentry-spark-btn" aria-pressed="false" '
            f'data-spark-label="{_html_esc(label)}" data-spark-text="{_html_esc(text)}" '
            'onclick="pickReentrySpark(this)">'
            f'<span class="reentry-spark-tag">{_html_esc(label)}</span>'
            f'<span class="reentry-spark-text">{_html_esc(text)}</span>'
            '<span class="reentry-spark-check" aria-hidden="true"></span>'
            "</button>"
        )
    if spark_buttons:
        blocks.append(
            '<div class="reentry-brief-block reentry-brief-ideas">'
            '<h4 class="reentry-brief-label">Ideas for what happens next</h4>'
            '<p class="reentry-spark-hint">Pick one to keep it above the page while you write.</p>'
            f'<div class="reentry-sparks-list">{"".join(spark_buttons)}</div>'
            "</div>"
        )
    if push:
        kind = str(push.get("type") or "")
        note = str(push.get("note") or "").strip()
        quote = str(push.get("quote") or "").strip()
        chapter = str(push.get("chapter") or "").strip()
        title = str(push.get("scene_title") or "").strip()
        push_body = ""
        if kind == "own_line" and quote:
            loc = " &middot; ".join(p for p in (_html_esc(chapter), _html_esc(title)) if p)
            push_body = (
                f'<p class="reentry-push-quote">&ldquo;{_html_esc(quote)}&rdquo;</p>'
                f'<p class="reentry-push-note">{_html_esc(note)}'
                + (f' <span class="reentry-push-loc">You wrote this in {loc}.</span>' if loc else "")
                + "</p>"
            )
        elif note:
            push_body = f'<p class="reentry-push-note">{_html_esc(note)}</p>'
        if push_body:
            blocks.append(
                '<div class="reentry-push-line">'
                f'<div class="reentry-push-body">{push_body}</div>'
                '<button type="button" class="reentry-icon-btn" '
                'onclick="dismissReentryPush(this)" aria-label="Dismiss" title="Dismiss">&times;</button>'
                "</div>"
            )

    return (
        '<div class="reentry-brief-head">'
        f'<span class="reentry-brief-kicker">{_ICON_SPARK}Your re-entry brief</span>'
        '<span class="reentry-brief-meta">From your last pages and notes</span>'
        "</div>"
        + "".join(blocks)
    )


def _only_repeats_title(chapter_label: str, title: str) -> bool:
    """True when a chapter label is just the scene's title with a number, as
    in a one-scene chapter named after it ("VII. A Mad Tea-Party")."""
    bare = re.sub(r"^\s*[ivxlcdm\d]+[.:)]\s*", "", chapter_label or "", flags=re.IGNORECASE)
    return bool(bare) and bare.casefold() == (title or "").strip().casefold()


def _days_between_iso(iso: str) -> int | None:
    try:
        moment = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return max(0, (datetime.now(moment.tzinfo).date() - moment.date()).days)


def _render_recent_changes_card(
    entries: list[dict[str, object]],
    git_available: bool,
    cfg: Config,
    titles: dict[str, str] | None = None,
    *,
    scenes: list[SceneStats] | None = None,
    display_scenes: list[SceneStats] | None = None,
    root: Path | None = None,
    days_away: int | None = None,
    show_changed: bool = True,
) -> str:
    """"Pick up where you left off": story-first hero card for the most recently
    worked scene, with every recently changed file folded away underneath.

    *days_away* is how long since the last writing day (see
    ``goals.days_since_last_active``); two or more turns the card's greeting
    into a welcome back.
    """
    del git_available
    titles = titles or {}
    if not entries and not scenes:
        return ""

    def when_html(entry: dict[str, object]) -> str:
        when = _recent_when(str(entry.get("modified_at") or ""))
        tag = (
            '<span class="recent-uncommitted" title="Changed since your last commit">not committed</span>'
            if entry.get("uncommitted") else ""
        )
        return f'<span class="recent-meta">{tag}<span class="recent-when">{_html_esc(when)}</span></span>'

    if scenes:
        ordered = list(display_scenes) if display_scenes else list(scenes)
        hero, modified_at = (
            select_hero_scene(scenes, entries, root, cfg, display_scenes=ordered)
            if root is not None
            else (ordered[-1], "")
        )
        if hero is not None:
            hero_rel = _clean_scene_path(hero.path, cfg)
            fm = hero.frontmatter if isinstance(hero.frontmatter, dict) else {}

            # Chapter label, unless it only repeats the scene's own title
            # (a one-scene chapter named after it): then the folder's number.
            chapter_label = format_chapter_label(hero.chapter)
            if _only_repeats_title(chapter_label, hero.title):
                chapter_label = format_chapter_label(hero.path.parent.name)
            pov = str(fm.get("pov") or "").strip()
            loc = str(hero.location or "").strip()
            status_raw = str(hero.status or "").strip().lower()
            status_label = {
                "draft": "Draft",
                "revision": "In revision",
                "done": "Done",
            }.get(status_raw, hero.status.strip().title() if status_raw else "")
            word_label = f"{hero.words:,} {'word' if hero.words == 1 else 'words'}" if hero.words else "Blank page"
            eyebrow_parts = [
                p for p in (
                    chapter_label,
                    f"{pov}’s point of view" if pov else "",
                    loc if loc and loc != hero.path.parent.name else "",
                    word_label,
                    status_label,
                ) if p
            ]
            eyebrow_html = "".join(
                f'<span class="reentry-eyebrow-part">{_html_esc(part)}</span>' for part in eyebrow_parts
            )

            away = days_away if days_away is not None else (_days_between_iso(modified_at) if modified_at else None)
            returning = away is not None and away >= 2
            when_text = _recent_when(modified_at) if modified_at else ""
            when_html_badge = ""
            if when_text:
                ago = f" &middot; {away} days ago" if returning else ""
                when_html_badge = (
                    f'<span class="reentry-when">{_ICON_CLOCK}Last wrote {_html_esc(when_text)}{ago}</span>'
                )
            greeting = '<p class="reentry-greeting">Welcome back</p>' if returning else ""

            excerpt = extract_closing_excerpt(hero)
            excerpt_paras = [p for p in excerpt.split("\n\n") if p.strip()] if excerpt else []
            if excerpt_paras:
                rendered_paras = "".join(f'<p>{_html_esc(p)}</p>' for p in excerpt_paras)
                excerpt_html = (
                    '<figure class="reentry-page">'
                    f'<blockquote class="reentry-excerpt">{rendered_paras}</blockquote>'
                    '<figcaption class="sr-only">The last lines of the scene, where you stopped.</figcaption>'
                    "</figure>"
                )
            else:
                excerpt_html = '<p class="reentry-empty-page">This scene is still a blank page. A first line is all it needs.</p>'

            crumb = extract_last_breadcrumb(hero)
            crumb_in_tail = False
            crumb_html = ""
            if crumb is not None:
                kind, crumb_text, crumb_in_tail = crumb
                label = "Your note" if kind == "NOTE" else "Your TODO"
                extra_count = max(0, len(hero.todos) + len(hero.notes) - 1)
                extra_html = (
                    f'<span class="reentry-breadcrumb-more">+{extra_count} more</span>'
                    if extra_count else ""
                )
                crumb_html = (
                    '<div class="reentry-breadcrumb">'
                    f"{_ICON_NOTE}"
                    f'<span class="reentry-breadcrumb-label">{label}</span>'
                    f'<span class="reentry-breadcrumb-text">{_html_esc(crumb_text)}</span>'
                    f"{extra_html}"
                    "</div>"
                )

            goal, conflict = scene_job_line(hero)
            job_rows: list[str] = []
            if goal:
                job_rows.append(
                    '<div class="reentry-job-row"><dt>Goal</dt>'
                    f'<dd>{_html_esc(goal)}</dd></div>'
                )
            if conflict:
                job_rows.append(
                    '<div class="reentry-job-row"><dt>Conflict</dt>'
                    f'<dd>{_html_esc(conflict)}</dd></div>'
                )
            job_html = f'<dl class="reentry-job">{"".join(job_rows)}</dl>' if job_rows else ""

            # Where next is what changed this week, newest first, without
            # the scene the card is already picking up.
            changed_rows = _recent_jump_rows(entries, titles, exclude={hero_rel}) if show_changed else []
            quick_html = _render_where_next(changed_rows)

            focus_crumb = "true" if crumb_in_tail else "false"
            return (
                f'<section id="reentryCard" class="card recent-card reentry-card{" is-returning" if returning else ""}" '
                f'data-hero-scene="{_html_esc(hero_rel)}" '
                'aria-labelledby="recentTitle">'
                '<div class="reentry-head">'
                f'<div class="reentry-head-text">{greeting}'
                '<h2 id="recentTitle" class="card-title">Pick up where you left off</h2></div>'
                f"{when_html_badge}"
                "</div>"
                '<div class="reentry-main">'
                + (f'<p class="reentry-eyebrow">{eyebrow_html}</p>' if eyebrow_html else "")
                + f'<h3 class="reentry-scene-title">{_html_esc(hero.title)}</h3>'
                + excerpt_html
                + crumb_html
                + '<div class="reentry-actions">'
                + '<button type="button" class="primary-button reentry-continue-btn" '
                + f'data-scene-path="{_html_esc(hero_rel)}" '
                + f'onclick="openSceneAndEdit(this.dataset.scenePath, {{focusBreadcrumb: {focus_crumb}, edit: false}})">'
                + 'Continue writing<span class="reentry-arrow" aria-hidden="true">&rarr;</span></button>'
                + '<div id="reentryCatchupWrap" class="reentry-catchup-wrap ai-only" hidden>'
                + '<div class="reentry-catchup-split">'
                + '<button type="button" id="reentryCatchupBtn" class="reentry-catchup-btn" '
                + 'title="Put a catch-up prompt for this scene in the chat box. Nothing is sent until you press Send." '
                + f'data-scene-path="{_html_esc(hero_rel)}" '
                + f'onclick="requestReentryBrief(this.dataset.scenePath)">{_ICON_SPARK}Catch me up</button>'
                + '<button type="button" id="reentryModelChip" class="reentry-catchup-chip" '
                + 'onclick="toggleReentryModelPicker()" aria-haspopup="dialog" aria-expanded="false" '
                + 'title="Choose agent, model, and reasoning effort for Catch me up">'
                + '<span id="reentryAgentName" class="reentry-catchup-agent">Codex</span>'
                + '<span class="discuss-model-sep" aria-hidden="true">&middot;</span>'
                + '<span id="reentryModelLabel" class="discuss-model-name">Default</span>'
                + '<span id="reentryModelEffortSep" class="discuss-model-sep" aria-hidden="true" hidden>&middot;</span>'
                + '<span id="reentryModelEffort" class="discuss-model-effort" hidden></span>'
                + '<span class="discuss-model-caret" aria-hidden="true">&#9662;</span>'
                + '</button>'
                + '</div>'
                + '<div id="reentryModelPicker" class="discuss-model-picker reentry-model-picker" role="dialog" aria-label="Choose agent, model, and effort" hidden>'
                + '<div class="reentry-picker-agent-head">'
                + '<strong>Agent</strong>'
                + '<div id="reentryAgentSwitch" class="scene-view-switch" role="group" aria-label="Agent">'
                + '<button type="button" class="scene-view-btn" data-reentry-agent="codex" onclick="chooseReentryAgent(\'codex\')" aria-pressed="false">Codex</button>'
                + '<button type="button" class="scene-view-btn" data-reentry-agent="claude" onclick="chooseReentryAgent(\'claude\')" aria-pressed="false">Claude</button>'
                + '<button type="button" class="scene-view-btn" data-reentry-agent="agy" onclick="chooseReentryAgent(\'agy\')" aria-pressed="false">Agy</button>'
                + '</div>'
                + '</div>'
                + '<div class="discuss-model-picker-head"><strong>Model</strong><span>For Catch me up</span></div>'
                + '<div id="reentryModelList" class="discuss-model-list" role="radiogroup" aria-label="Model"></div>'
                + '<div class="discuss-model-effort-head"><strong>Reasoning effort</strong><span id="reentryModelEffortDesc"></span></div>'
                + '<div id="reentryModelEfforts" class="discuss-model-efforts" role="group" aria-label="Reasoning effort"></div>'
                + '<p id="reentryModelFoot" class="discuss-model-foot"></p>'
                + '</div>'
                + '</div>'
                + "</div>"
                + job_html
                + quick_html
                + "</div>"
                + "</section>"
            )

    scene_rows: list[str] = []
    for entry in entries:
        scene_path = str(entry.get("scene_path") or "")
        if not (entry.get("is_scene") and scene_path):
            continue
        title = titles.get(scene_path) or Path(scene_path).stem
        chapter = format_chapter_label(Path(scene_path).parent.name)
        scene_rows.append(
            '<li class="recent-row">'
            f'<button type="button" class="recent-scene-link" data-scene-path="{_html_esc(scene_path)}" '
            f'onclick="openSceneModal(this.dataset.scenePath)" title="{_html_esc(scene_path)}">'
            f'{_html_esc(title)}</button>'
            f'<span class="recent-chapter">{_html_esc(chapter)}</span>{when_html(entry)}</li>'
        )
        if len(scene_rows) == 5:
            break

    scenes_html = (
        f'<ul class="recent-list">{"".join(scene_rows)}</ul>' if scene_rows
        else '<p class="section-note">No scene has changed this week.</p>'
    )
    return (
        '<section class="card recent-card" aria-labelledby="recentTitle">'
        '<div class="card-header"><h2 id="recentTitle" class="card-title">Pick up where you left off</h2></div>'
        f"{scenes_html}"
        "</section>"
    )


def build_dashboard(
    root: Path,
    cfg: Config | None = None,
    *,
    history_rows: list[HistoryRow] | None = None,
    session_token: str = "",
    static_snapshot: str = "",
    snapshot_meta: dict[str, str] | None = None,
) -> str:
    """Produce the full HTML dashboard for the repo at ``root``.

    ``static_snapshot`` renders the page :mod:`proseview.snapshot` publishes,
    with no server behind it: ``"read-only"``, or ``"demo"``, which also lets
    a visitor try editing with saves that stay in their tab. ``snapshot_meta``
    carries the title, description, address and preview image a snapshot
    gives link previews.
    """
    cfg = cfg or Config.load(root)
    # MATTR/MTLD are read only by the Analysis tab, which fetches them on
    # demand, so a dashboard rebuild no longer pays for that pass.
    from .scenes import load_spine

    spine = load_spine(root, cfg)
    scenes = collect_scene_stats(root, cfg, lexical=False, spine=spine)
    display_scenes = sort_scenes(filter_scenes(scenes, "all", cfg), "path", False)
    history = load_history(root, cfg) if history_rows is None else history_rows
    delta = working_copy_delta(root, cfg, history, scenes)
    goals = (
        compute_goals(
            history, cfg, delta,
            total_words=sum(s.words for s in scenes),
            chapter_count=len({s.chapter_id or s.chapter for s in scenes}),
        )
        if (history or delta.words_added_today or delta.worked_days
                or delta.day_totals or delta.day_changes) else None
    )
    tree_nodes = build_tree(root, cfg)
    sidebar_nodes = build_sidebar_tree(root, cfg, spine=spine, configured_only=bool(static_snapshot))
    repository_nodes = build_repository_tree(root, cfg, spine=spine)
    recent_entries, recent_git = recent_changes(root, cfg, spine=spine)
    return render_html_report(
        scenes,
        display_scenes,
        root,
        None,
        cfg,
        goals=goals,
        tree_nodes=tree_nodes,
        sidebar_nodes=sidebar_nodes,
        repository_nodes=repository_nodes,
        recent_entries=recent_entries,
        recent_git=recent_git,
        session_token=session_token,
        static_snapshot=static_snapshot,
        snapshot_meta=snapshot_meta,
    )


#: The checks whose rate the scene panel shows beside their count.
RATED_PASSES: tuple[str, ...] = ("passive_voice", "first_person", "crutch_words", "sensory")


def _pass_rate_medians(scenes: list[SceneStats], highlights: dict[str, dict[str, object]], clean_path) -> dict[str, float]:
    rates: dict[str, list[float]] = {name: [] for name in RATED_PASSES}
    for scene in scenes:
        payload = highlights.get(clean_path(scene.path)) or {}
        if not scene.words:
            continue
        for name in RATED_PASSES:
            # A scene told in first person marks no "I" on purpose; it is not
            # a scene with none, so it does not pull the typical rate down.
            if name == "first_person" and (payload.get("stats") or {}).get("told_in_first_person"):
                continue
            rates[name].append(len((payload.get("highlights") or {}).get(name) or []) * 1000 / scene.words)
    return {name: round(statistics.median(values), 2) for name, values in rates.items() if values}


def _sentence_bucket_shares(scenes: list[SceneStats]) -> list[float]:
    """The median scene's share of sentences in each length bucket."""
    shares: list[list[float]] = []
    for scene in scenes:
        counts = sentence_buckets(sentence_lengths(scene.text))
        whole = sum(counts)
        if whole:
            shares.append([n / whole for n in counts])
    if not shares:
        return []
    return [round(statistics.median(row[i] for row in shares), 4) for i in range(len(SENTENCE_BUCKETS) + 1)]


def _scene_stopwords(content_stopwords: set[str], frontmatter: object) -> set[str]:
    """The book's content stopwords and the names in one scene's own cast."""
    fm = frontmatter if isinstance(frontmatter, dict) else {}
    cast = fm.get("characters") or []
    if not isinstance(cast, (list, tuple)):
        cast = [cast]
    names = [str(c) for c in cast] + [str(fm.get("pov") or "")]
    return content_stopwords | {t for name in names for t in lexical_tokens(name)}


def scene_highlights(root: Path, cfg: Config, rel: str) -> dict[str, object] | None:
    """One scene's highlight payload, as :func:`build_scene_data` builds it.

    The page loads a scene's marks when the scene opens rather than carrying
    every scene's in the page, so this works out a single scene on its own.
    None when *rel* is not a scene inside the manuscript.
    """
    man_dir = resolve_manuscript_dir(root, cfg.manuscript_subdir).resolve()
    path = (man_dir / rel).resolve()
    if not path.is_relative_to(man_dir) or path.suffix != ".md" or not path.is_file():
        return None
    frontmatter, body = split_frontmatter(read_repo_text(path))
    text = extract_scene_text(body)
    content_stopwords = build_content_stopwords(root, cfg.characters_dir)
    _score, terms = top_repeated_content_words(prose_only(text), content_stopwords)
    return compute_scene_highlights(
        text, repeat_terms=terms, pov=(frontmatter or {}).get("pov", "") if isinstance(frontmatter, dict) else "",
        stopwords=_scene_stopwords(content_stopwords, frontmatter),
    )


def highlight_counts(highlights_by_path: dict[str, dict[str, object]]) -> dict[str, dict[str, int]]:
    """How many marks each pass has in each scene: all the page carries up front."""
    out: dict[str, dict[str, int]] = {}
    for path, payload in highlights_by_path.items():
        counts = {name: len(hits) for name, hits in (payload.get("highlights") or {}).items() if hits}
        # An echo is a group of marks; the list counts the groups.
        if counts.get("echoes"):
            counts["echoes"] = echo_count(payload["highlights"]["echoes"])
        # So the First Person row can say why it has none before the marks load.
        if (payload.get("stats") or {}).get("told_in_first_person"):
            counts["_told_first"] = 1
        out[path] = counts
    return out


def build_scene_data(
    scenes: list[SceneStats],
    root: Path,
    cfg: Config,
) -> dict[str, object]:
    """Build the JSON payload consumed by ``/data.json`` and embedded in the
    initial HTML.

    Returns a dict with three keys:

    - ``contents``: ``{display_path: prose_text}`` for the embedded ProseMirror
      editor and the highlight overlays.
    - ``meta``: ``{display_path: scene_meta_dict}`` for the scene header,
      stats grid, todos, and notes.
    - ``highlightsByPath``: ``{display_path: {paragraphs, highlights}}`` for
      the highlight passes.

    The data shape is identical to what the template embeds for first paint,
    so a client can hot-refresh the open scene by fetching ``/data.json``
    without a full page reload.
    """
    manuscript_prefix = cfg.manuscript_subdir + "/"

    def clean_path(path: Path) -> str:
        # as_posix, not str: these become keys in the embedded JSON and the
        # fragments of every scene URL. On Windows str() yields backslashes,
        # so the browser looks up "ch01/one.md" against "ch01\\one.md" and
        # finds nothing.
        text = path.as_posix()
        return text[len(manuscript_prefix):] if text.startswith(manuscript_prefix) else text

    def _compute_char_mentions(scene: SceneStats) -> dict[str, dict[str, int]]:
        chars = scene.frontmatter.get("characters") if isinstance(scene.frontmatter, dict) else None
        if not chars:
            return {}
        if not isinstance(chars, (list, tuple)):
            chars = [chars]

        # Speech as every other measure reads it: curly single quotes included.
        dlg_spans = text_dialogue_spans(scene.text)
        mentions: dict[str, dict[str, int]] = {}

        for c in chars:
            if not isinstance(c, str) or not c.strip():
                continue
            c_name = c.strip()
            c_pattern = re.compile(rf"\b{re.escape(c_name)}\b", re.IGNORECASE)
            
            dlg_count = 0
            prose_count = 0
            
            for m in c_pattern.finditer(scene.text):
                start = m.start()
                is_dlg = any(ds <= start < de for ds, de in dlg_spans)
                if is_dlg:
                    dlg_count += 1
                else:
                    prose_count += 1
            
            mentions[c_name] = {"dialogue": dlg_count, "prose": prose_count}
            
        return mentions

    contents = {clean_path(s.path): s.text for s in scenes}
    # The repeats pass's own stopwords, so echoes skip character names too,
    # and the scene's own cast from its frontmatter.
    content_stopwords = build_content_stopwords(root, cfg.characters_dir)

    highlights = {
        clean_path(s.path): compute_scene_highlights(s.text, repeat_terms=s.repetition_examples,
                                                  pov=s.frontmatter.get("pov", ""),
                                                  stopwords=_scene_stopwords(content_stopwords, s.frontmatter))
        for s in scenes
    }
    label_slots, _label_catalog = resolve_label_catalog(scenes, cfg)
    meta = {
        clean_path(scene.path): {
            "title": scene.title,
            "chapter": scene.chapter,
            "chapter_id": scene.chapter_id,
            **({"chapter_heading": scene.chapter} if cfg.natural_scene_order or cfg.longform_index else {}),
            "label": scene.label,
            "label_slot": label_slots.get(scene.label) if scene.label else None,
            "repeats": scene.repetition_examples,
            "avg_sent": scene.avg_sentence_words,
            "sent_stdev": scene.sent_len_stdev,
            "dlg_pct": scene.dialogue_pct,
            "first_person": scene.first_person_per_1k,
            "italics": scene.italics_per_1k,
            "questions": scene.questions_per_1k,
            "para_words": scene.avg_paragraph_words,
            "signals": revision_signal(scene, cfg).split(". "),
            "read_min": scene.reading_minutes,
            "words": scene.words,
            "passive": scene.passive_per_1k,
            "crutch": scene.crutch_per_1k,
            "sensory": scene.sensory_density,
            "energy": scene.energy_score,
            "top_dlg": scene.top_dialogue_words,
            "abs_path": str((root / scene.path).resolve()),
            "fm": scene.frontmatter,
            "filters": (
                sum(len(re.findall(rf"\b{verb}\b", scene.text, re.IGNORECASE)) for verb in FILTER_VERBS)
                * 1000 / scene.words
                if scene.words else 0
            ),
            "char_mentions": _compute_char_mentions(scene),
            "mattr": scene.mattr,
            "mtld": scene.mtld,
            "todos": scene.todos,
            "notes": scene.notes,
            "txt_line_offset": scene.txt_line_offset,
            "frontmatter_text": scene.frontmatter_text,
            "mtime": (root / scene.path).stat().st_mtime,
            # A stable token for the exact Markdown source that produced the
            # browser's ProseMirror document. Selection offsets belong to that
            # rendered document, not to a server-side Markdown approximation.
            "revision": hashlib.sha256(scene.text.encode("utf-8")).hexdigest(),
        }
        for scene in scenes
    }
    medians = {
        "words": statistics.median([s.words for s in scenes]) if scenes else 0,
        "avg_sent": statistics.median([s.avg_sentence_words for s in scenes]) if scenes else 0.0,
        "sent_stdev": statistics.median([s.sent_len_stdev for s in scenes]) if scenes else 0.0,
        "dlg_pct": statistics.median([s.dialogue_pct for s in scenes]) if scenes else 0.0,
        "sensory": statistics.median([s.sensory_density for s in scenes]) if scenes else 0.0,
        "first_person": statistics.median([s.first_person_per_1k for s in scenes]) if scenes else 0.0,
        "passive": statistics.median([s.passive_per_1k for s in scenes]) if scenes else 0.0,
        "crutch": statistics.median([s.crutch_per_1k for s in scenes]) if scenes else 0.0,
        # The book's mix of sentence lengths, as shares per bucket: the outline
        # the scene panel's Spread view draws behind a scene's own.
        "sent_buckets": _sentence_bucket_shares(scenes),
        # A check's marks per 1,000 words in the median scene: the "typical"
        # beside each rate in the scene panel's checks, counted as the marks are.
        "pass_rates": _pass_rate_medians(scenes, highlights, clean_path),
    }

    return {"contents": contents, "meta": meta, "highlightsByPath": highlights, "medians": medians}

def _scene_table_body(
    display_scenes: list[SceneStats],
    root: Path,
    cfg: Config,
    editor_label: str,
    *,
    analysis: bool,
) -> str:
    """Render the scene table rows.

    The Overview's form (``analysis=False``) is a title and a word count, so
    it can be built from a scan that never ran the lexical passes. The
    Analysis tab asks for the full form, with word variety, keywords, the most
    repeated word, dialogue and sentence length.
    """
    manuscript_prefix = cfg.manuscript_subdir + "/"

    def clean_path(path: Path) -> str:
        # as_posix, not str: these become keys in the embedded JSON and the
        # fragments of every scene URL. On Windows str() yields backslashes,
        # so the browser looks up "ch01/one.md" against "ch01\\one.md" and
        # finds nothing.
        text = path.as_posix()
        return text[len(manuscript_prefix):] if text.startswith(manuscript_prefix) else text

    span = 7 if analysis else 7
    label_slots, _ = resolve_label_catalog(display_scenes, cfg)
    max_words = max((s.words for s in display_scenes), default=0)
    chapter_meta: dict[str, dict[str, int]] = {}
    for s in display_scenes:
        st = chapter_meta.setdefault(s.chapter_id or s.chapter, {"words": 0, "scenes": 0, "todos": 0, "done": 0})
        st["words"] += s.words
        st["scenes"] += 1
        st["todos"] += len(s.todos)
        if (s.status or "").strip().lower() == "done":
            st["done"] += 1

    body = ""
    last_chapter = None
    # The Overview also shows how far into the book each row ends: the words
    # of every scene up to and including it, in book order.
    running = 0
    for scene in display_scenes:
        ch_key = scene.chapter_id or scene.chapter or "chapter"
        if ch_key != last_chapter:
            c_info = chapter_meta.get(ch_key, {"words": 0, "scenes": 0, "todos": 0, "done": 0})
            chapter_total = c_info["words"]
            chapter_label = f"Chapter {scene.chapter}" if scene.chapter.isdigit() else scene.chapter
            if analysis:
                body += (
                    f'<tr class="ch-row chapter-row">'
                    f'<td>{html.escape(chapter_label)}</td><td class="num-col">{chapter_total:,}</td>'
                    f'<td colspan="{span - 2}"></td>'
                    "</tr>"
                )
            else:
                meta_parts = [f"{c_info['scenes']} {'scene' if c_info['scenes'] == 1 else 'scenes'}"]
                if c_info["done"] and c_info["done"] == c_info["scenes"]:
                    meta_parts.append("all done")
                elif c_info["done"]:
                    meta_parts.append(f"{c_info['done']}/{c_info['scenes']} done")
                if c_info["todos"]:
                    meta_parts.append(f"{c_info['todos']} {'todo' if c_info['todos'] == 1 else 'todos'}")
                ch_meta_html = f'<span class="chapter-summary-meta">{" &middot; ".join(meta_parts)}</span>'
                body += (
                    f'<tr class="ch-row chapter-row" data-chapter-key="{html.escape(ch_key, quote=True)}">'
                    f'<td><button type="button" class="chapter-collapse-btn" aria-expanded="true" '
                    f'data-chapter-key="{html.escape(ch_key, quote=True)}" onclick="toggleOverviewChapter(this)">'
                    f'<span class="chapter-caret" aria-hidden="true">&#9662;</span>'
                    f'<span>{html.escape(chapter_label)}</span>{ch_meta_html}</button></td>'
                    '<td class="col-pov"></td><td class="col-place"></td><td class="col-status"></td>'
                    '<td class="num-col col-dlg"></td>'
                    f'<td class="num-col">{chapter_total:,}</td>'
                    f'<td class="num-col running-col">{running + chapter_total:,}</td>'
                    "</tr>"
                )
            last_chapter = ch_key

        display_path = clean_path(scene.path)
        display_path_attr = html.escape(display_path, quote=True)
        todo_count = len(scene.todos)
        note_count = len(scene.notes)
        status_slug = re.sub(r'[^a-z0-9]+', '-', scene.status.lower()) if scene.status else 'unknown'
        # Almost every scene is a draft; a tag on each row said nothing. Only
        # a status that differs from it is worth a tag.
        status_badge = (
            f'<span class="badge status-badge status-{status_slug}">{html.escape(scene.status)}</span> '
            if (analysis and status_slug not in ("draft", "drafted", "unknown")) else ""
        )
        todo_badge = (
            f'<span class="badge todo-badge" title="{todo_count} TODO(s)">{todo_count} todo</span> '
            if todo_count else ''
        )
        note_badge = (
            f'<span class="badge note-badge" title="{note_count} note(s)">{note_count} note</span> '
            if note_count else ''
        )

        outlier = analysis and scene_is_outlier(scene, cfg)
        alert_badge = ""
        if outlier:
            msg = html.escape(revision_signal(scene, cfg), quote=True)
            alert_badge = f'<span class="badge badge-review" title="{msg}" style="cursor:help;">Repeats words</span> '

        fm_dict = scene.frontmatter if isinstance(scene.frontmatter, dict) else {}
        missing_beats = 0 if (fm_dict.get("goal") or fm_dict.get("conflict")) else 1
        label_text = scene.label
        label_slot = label_slots.get(label_text) if label_text else None
        if label_text and label_slot is not None:
            if isinstance(label_slot, str) and label_slot.startswith("#"):
                label_color = label_slot
            elif label_slot == "other":
                label_color = "var(--accent-neutral)"
            else:
                label_color = f"var(--story-c{label_slot})"
            label_dot = (
                f'<span class="table-label-dot" style="--label-color:{label_color}" '
                f'title="Label: {html.escape(label_text, quote=True)}" aria-hidden="true"></span>'
            )
            label_badge = (
                f'<span class="badge label-pill" style="--label-color:{label_color}">'
                f'{html.escape(label_text)}</span> '
            )
        else:
            label_dot = ""
            label_badge = ""
        style_attrs = (
            f'data-dlg="{scene.dialogue_pct}" data-sent="{scene.avg_sentence_words}" '
            f'data-rep="{scene.repetition_score}" data-review="{1 if outlier else 0}" '
            if analysis else ""
        )
        row_chapter_attr = "" if analysis else f'data-chapter-key="{html.escape(ch_key, quote=True)}" '
        if not analysis:
            pct = (scene.words / max_words * 100.0) if max_words > 0 and scene.words > 0 else 0.0
            words_cell = (
                f'<td class="num-col words-bar-cell" style="--word-pct:{pct:.1f}%">'
                f'<span class="words-bar-fill" aria-hidden="true"></span>'
                f'<span class="words-bar-val">{scene.words:,}</span></td>'
            )
        else:
            words_cell = f'<td class="num-col">{scene.words:,}</td>'

        body += (
            f'<tr class="scene-row" {style_attrs}{row_chapter_attr}'
            f'data-words="{scene.words}" data-missing-beats="{missing_beats}" '
            f'data-todos="{todo_count}" data-notes="{note_count}" data-status="{status_slug}" '
            f'data-label="{html.escape(label_text, quote=True)}">'

            f'<td>{label_dot}<button type="button" class="scene-table-link" data-scene-path="{display_path_attr}" '
            f'title="{display_path_attr}" '
            f'onclick="openSceneModal(this.dataset.scenePath)">{html.escape(scene.title or display_path)}</button>'
            f'<span class="scene-row-tags">{alert_badge}{status_badge}{label_badge}{todo_badge}{note_badge}</span></td>'
        )
        if not analysis:
            pov_raw = str(fm_dict.get("pov") or "").strip()
            place_raw = str(fm_dict.get("where") or fm_dict.get("location") or "").strip()
            if not place_raw and scene.location and scene.location != scene.path.parent.name:
                place_raw = scene.location
            status_display = {
                "draft": "Draft",
                "drafted": "Draft",
                "revision": "In revision",
                "done": "Done",
            }.get(status_slug, scene.status.strip() if scene.status else "")
            pov_cell = html.escape(pov_raw) if pov_raw else '<span class="muted-dash">&mdash;</span>'
            place_cell = html.escape(place_raw) if place_raw else '<span class="muted-dash">&mdash;</span>'
            status_cell = (
                f'<span class="table-status-pill is-{status_slug}">{html.escape(status_display)}</span>'
                if status_display else '<span class="muted-dash">&mdash;</span>'
            )
            dlg_cell = f'{round(scene.dialogue_pct)}%' if scene.words > 0 else '<span class="muted-dash">&mdash;</span>'
            running += scene.words
            body += (
                f'<td class="col-pov">{pov_cell}</td>'
                f'<td class="col-place">{place_cell}</td>'
                f'<td class="col-status">{status_cell}</td>'
                f'<td class="num-col col-dlg">{dlg_cell}</td>'
                f'{words_cell}'
                f'<td class="num-col running-col">{running:,}</td></tr>'
            )
            continue
        body += words_cell
        # An empty scene has nothing to measure: a dash, not a row of zeros
        # that reads like the worst prose in the book.
        if scene.words <= 0:
            dash = '<td class="num-col"><span class="muted-dash">—</span></td>'
            body += dash + "<td></td><td></td>" + dash + dash + "</tr>"
            continue
        m_pos = goal_position(scene.mattr, cfg.mattr_band)
        l_pos = goal_position(scene.mtld, cfg.mtld_band)
        body += (
            f'<td class="num-col"><span class="badge badge-{m_pos}">{scene.mattr:.3f}</span> '
            f'<span class="badge badge-{l_pos}">{scene.mtld:.0f}</span></td>'
            f'<td class="keywords-col">{html.escape(", ".join(scene.flavor_words))}</td>'
            f'<td><span class="badge {"badge-low" if scene.repetition_score > 25 else ""}">'
            f'{html.escape(scene.repetition_examples[0] if scene.repetition_examples else "")}</span></td>'
            f'<td class="num-col"><span class="badge {"badge-low" if scene.dialogue_pct > 45 else ""}">'
            f"{scene.dialogue_pct:.0f}%</span></td>"
            f'<td class="num-col"><span class="badge {"badge-low" if scene.avg_sentence_words < 8 or scene.avg_sentence_words > 19 else ""}">'
            f"{scene.avg_sentence_words:.1f}</span></td>"
            "</tr>"
        )
    return body


def _analysis_findings(scenes: list[SceneStats], cfg: Config, clean_path) -> list[dict[str, object]]:
    """What the Analysis tab says first, in plain sentences.

    Each finding names its scenes and, where the table can show them, the
    filter that does. Nothing here is a verdict: dialogue-heavy or clipped
    scenes may be exactly what the book wants, so the wording only says what
    the numbers are.
    """
    def plural(n: int, one: str, many: str) -> str:
        return f"{n} {one if n == 1 else many}"

    def names(group: list[SceneStats]) -> list[dict[str, str]]:
        return [{"title": s.title, "path": clean_path(s.path)} for s in group[:6]]

    # tone: "ok" reads as all clear, "review" as worth a look, "note" as
    # neutral information. It only picks the marker beside the sentence.
    # short: the same finding in a few words, for the Overview's Analysis card.

    measured = [s for s in scenes if s.words > 0]
    findings: list[dict[str, object]] = []
    shared: dict[str, list[str]] = {}
    for s in scenes:
        if s.chapter_shared:
            folder = s.path.parent.name
            if folder not in shared.setdefault(s.chapter_shared, []):
                shared[s.chapter_shared].append(folder)
    for name, folders in shared.items():
        count = "Two" if len(folders) == 2 else str(len(folders))
        listed = ", ".join(folders[:-1]) + " and " + folders[-1]
        findings.append({
            "text": f"{count} folders, {listed}, {'both' if len(folders) == 2 else 'all'} say chapter {name}.",
            "short": f"{count} folders say chapter {name}",
            "tip": "Each folder is shown as its own chapter. Give one of them its own chapter: number "
                   "in its scenes' frontmatter if they are different chapters.",
            "filter": "",
            "scenes": [],
            "total": 0,
            "tone": "review",
        })
    list_labeled = [s for s in scenes if s.label_is_list]
    if list_labeled:
        key_name = cfg.story.label_field
        findings.append({
            "text": f"{plural(len(list_labeled), 'scene writes', 'scenes write')} {key_name}: as a list.",
            "short": f"{plural(len(list_labeled), 'scene has', 'scenes have')} {key_name} as a list",
            "tip": "Each scene carries one label. Proseview uses the first item in the list and leaves your frontmatter untouched.",
            "filter": "",
            "scenes": names(list_labeled),
            "total": len(list_labeled),
            "tone": "note",
        })
    repeating = [s for s in measured if scene_is_outlier(s, cfg)]
    findings.append({
        "text": (
            f"{plural(len(repeating), 'scene repeats', 'scenes repeat')} words more than the usual range in Settings → Word variety."
            if repeating else "No scene repeats words more than the usual range in Settings → Word variety."
        ),
        "short": f"{plural(len(repeating), 'scene repeats', 'scenes repeat')} words" if repeating else "Word variety looks normal",
        "tip": "Measured by word variety. Hover a scene's \u201cRepeats words\u201d tag to see which words.",
        "filter": "review" if repeating else "",
        "scenes": names(repeating),
        "total": len(repeating),
        "tone": "review" if repeating else "ok",
    })
    talky = [s for s in measured if s.dialogue_pct > 45]
    if talky:
        findings.append({
            "text": f"{plural(len(talky), 'scene is', 'scenes are')} mostly dialogue (over 45% in quotes).",
            "short": f"{plural(len(talky), 'scene is', 'scenes are')} mostly dialogue",
            "tip": "Not a problem in itself; worth a look if you meant these scenes to slow down.",
            "filter": "talky",
            "scenes": names(talky),
            "total": len(talky),
            "tone": "note",
        })
    clipped = [s for s in measured if s.avg_sentence_words < 8]
    if clipped:
        findings.append({
            "text": f"{plural(len(clipped), 'scene has', 'scenes have')} very short sentences (under 8 words on average).",
            "short": f"{plural(len(clipped), 'scene has', 'scenes have')} very short sentences",
            "tip": "Short sentences speed a scene up; a run of them can read as clipped.",
            "filter": "clipped",
            "scenes": names(clipped),
            "total": len(clipped),
            "tone": "note",
        })
    empty = [s for s in scenes if s.words <= 0]
    if empty:
        findings.append({
            "text": f"{plural(len(empty), 'scene has', 'scenes have')} no prose yet.",
            "short": f"{plural(len(empty), 'scene has', 'scenes have')} no prose yet",
            "tip": "TODO and NOTE comments don't count as prose.",
            "filter": "",
            "scenes": names(empty),
            "total": len(empty),
            "tone": "note",
        })
    return findings


def build_longform_outline(root: Path, cfg: Config) -> dict[str, object]:
    """Rebuild Outline after an indexed note starts or stops counting as a scene."""
    from .scenes import load_spine

    spine = load_spine(root, cfg)
    scenes = collect_scene_stats(root, cfg, lexical=False, spine=spine)
    display_scenes = sort_scenes(filter_scenes(scenes, "all", cfg), "path", False)
    data = build_scene_data(display_scenes, root, cfg)
    return {
        "contents": data["contents"],
        "meta": data["meta"],
        "paths": list(data["contents"]),
        "tableBody": _scene_table_body(
            display_scenes, root, cfg, _editor_label(cfg), analysis=False
        ),
        "sidebar": build_sidebar_tree(root, cfg, spine=spine),
    }


def build_revision_payload(root: Path, cfg: Config | None = None) -> dict[str, object]:
    """The Analysis tab's "Where you've revised the most", which reads git
    history and so arrives on its own, after the rest of the tab."""
    cfg = cfg or Config.load(root)
    scenes = collect_scene_stats(root, cfg)
    return {"revisionHeatmap": revision_heatmap_data(root, cfg, scenes)}


def build_analysis_payload(
    root: Path, cfg: Config | None = None, *, revisions: bool = True
) -> dict[str, object]:
    """Everything the Analysis tab needs, computed on demand.

    This is the expensive half of the old dashboard: the lexical and style
    passes over every scene, which cost roughly 60% of a full build. Nothing on
    the Overview tab reads any of it, so it is no longer paid on every rebuild.
    """
    cfg = cfg or Config.load(root)
    scenes = collect_scene_stats(root, cfg, lexical=True)
    display_scenes = sort_scenes(filter_scenes(scenes, "all", cfg), "path", False)

    manuscript_prefix = cfg.manuscript_subdir + "/"

    def clean_path(path: Path) -> str:
        # as_posix, not str: these become keys in the embedded JSON and the
        # fragments of every scene URL. On Windows str() yields backslashes,
        # so the browser looks up "ch01/one.md" against "ch01\\one.md" and
        # finds nothing.
        text = path.as_posix()
        return text[len(manuscript_prefix):] if text.startswith(manuscript_prefix) else text

    chapters = list({s.chapter_id or s.chapter: s.chapter for s in display_scenes}.values())



    lexical = calculate_lexical_stats("\n\n".join(scene.text for scene in scenes))

    def get_pct(value: float, minimum: float, maximum: float) -> float:
        return max(0, min(100, (value - minimum) / (maximum - minimum) * 100))

    m_start = get_pct(cfg.mattr_band[0], 0.65, 0.85)
    l_start = get_pct(cfg.mtld_band[0], 50, 180)
    measured = [scene for scene in scenes if scene.words > 0]
    flagged = [scene for scene in measured if scene_is_outlier(scene, cfg)]
    lowest_scenes = sorted(
        measured,
        key=lambda s: (-scene_severity(s, cfg), s.mtld / 100.0 + s.mattr),
    )[:3]

    payload: dict[str, object] = {
        "findings": _analysis_findings(scenes, cfg, clean_path),
        "tableBody": _scene_table_body(
            display_scenes, root, cfg, _editor_label(cfg), analysis=True
        ),
        # Same shapes the template used to inject, so the existing Chart.js
        # setup in 70-dashboard.js builds them without changes.
        "scatterChart": {
            "datasets": [
                {
                    "data": [
                        {
                            "x": scene.mattr,
                            "y": scene.mtld,
                            "label": clean_path(scene.path),
                            "title": scene.title or clean_path(scene.path),
                            "chapter": scene.chapter,
                            "words": scene.words,
                            "rep": scene.repetition_examples[0] if scene.repetition_examples else "",
                            "topReps": list(scene.repetition_examples[:3]),
                            "outlier": scene_is_outlier(scene, cfg),
                        }
                        for scene in measured
                    ]
                }
            ],
            "bands": {"mattr": list(cfg.mattr_band), "mtld": list(cfg.mtld_band)},
        },
        "lexical": {
            "mattr": round(lexical.mattr, 4),
            "mtld": round(lexical.mtld, 1),
            "mattrText": f"{lexical.mattr * 100:.1f}%",
            "mattrZoneLeft": f"{m_start:.1f}",
            # The bands are floors: everything from the low end up is healthy.
            "mattrZoneWidth": f"{100 - m_start:.1f}",
            "mattrMarkerLeft": f"{get_pct(lexical.mattr, 0.65, 0.85):.1f}",
            "mtldText": f"{int(lexical.mtld)} words",
            "mtldZoneLeft": f"{l_start:.1f}",
            "mtldZoneWidth": f"{100 - l_start:.1f}",
            "mtldMarkerLeft": f"{get_pct(lexical.mtld, 50, 180):.1f}",
            # The manuscript's own median, which the code has always computed
            # and always discarded. It is the more useful of the two references
            # for revision: it says which scenes are unusual *for this book*,
            # which is a question the genre band cannot answer.
            "mtldMedian": scene_mtld_median(scenes),
            "mattrMedian": scene_mattr_median(scenes),
            "mtldMedianText": f"{int(scene_mtld_median(scenes))} words",
            "mattrMedianText": f"{scene_mattr_median(scenes) * 100:.1f}%",
            "mattrBand": [cfg.mattr_band[0], cfg.mattr_band[1]],
            "mtldBand": [cfg.mtld_band[0], cfg.mtld_band[1]],
            # Settings → Word variety's name for these ranges.
            "genreLabel": lexical_bands(cfg, root)["label"],
            "sceneCount": len(measured),
            "flaggedCount": len(flagged),
            "lowestScenes": [
                {
                    "path": clean_path(scene.path),
                    "title": scene.title or clean_path(scene.path),
                    "chapter": scene.chapter,
                    "words": scene.words,
                    "mattr": round(scene.mattr, 4),
                    "mtld": round(scene.mtld, 1),
                    "rep": scene.repetition_examples[0] if scene.repetition_examples else "",
                    "outlier": scene_is_outlier(scene, cfg),
                }
                for scene in lowest_scenes
            ],
        },
    }
    if revisions:
        payload["revisionHeatmap"] = revision_heatmap_data(root, cfg, scenes)
    return payload


def render_html_report(
    scenes: list[SceneStats],
    display_scenes: list[SceneStats],
    root: Path,
    baseline: BaselineStats | None,
    cfg: Config | None = None,
    *,
    goals: Goals | None = None,
    tree_nodes: list[dict[str, object]] | None = None,
    sidebar_nodes: list[dict[str, object]] | None = None,
    repository_nodes: list[dict[str, object]] | None = None,
    recent_entries: list[dict[str, object]] | None = None,
    recent_git: bool | None = None,
    session_token: str = "",
    static_snapshot: str = "",
    snapshot_meta: dict[str, str] | None = None,
) -> str:
    del baseline

    cfg = cfg or Config.load(root)
    if tree_nodes is None:
        tree_nodes = build_tree(root, cfg)
    if sidebar_nodes is None:
        sidebar_nodes = build_sidebar_tree(root, cfg, configured_only=bool(static_snapshot))
    if repository_nodes is None:
        repository_nodes = build_repository_tree(root, cfg)
    if recent_entries is None:
        recent_entries, recent_git = recent_changes(root, cfg)
    elif recent_git is None:
        recent_git = True
    manuscript_prefix = cfg.manuscript_subdir + "/"
    scene_titles = {
        (s.path.as_posix()[len(manuscript_prefix):] if s.path.as_posix().startswith(manuscript_prefix)
         else s.path.as_posix()): s.title
        for s in scenes
    }
    recent_card_raw = _render_recent_changes_card(
        recent_entries,
        bool(recent_git),
        cfg,
        scene_titles,
        scenes=scenes,
        display_scenes=display_scenes,
        root=root,
        days_away=days_since_last_active(goals.rhythm)[0] if goals is not None else None,
        show_changed=not static_snapshot,
    )
    reentry_brief_tray = ""
    recent_card = recent_card_raw
    tray_marker = '<aside id="reentryBriefBox"'
    if tray_marker in recent_card_raw:
        recent_card, tray_part = recent_card_raw.split(tray_marker, 1)
        reentry_brief_tray = tray_marker + tray_part
    reentry_writer_card = ""
    if static_snapshot:
        # What the author touched this week, and what they have not
        # committed, is not something a reader of a published copy acts on.
        recent_card = ""
        reentry_brief_tray = ""

    total_words = sum(s.words for s in scenes)

    def clean_path(path: Path) -> str:
        # as_posix, not str: these become keys in the embedded JSON and the
        # fragments of every scene URL. On Windows str() yields backslashes,
        # so the browser looks up "ch01/one.md" against "ch01\\one.md" and
        # finds nothing.
        text = path.as_posix()
        return text[len(manuscript_prefix):] if text.startswith(manuscript_prefix) else text

    scene_data = build_scene_data(scenes, root, cfg)
    scene_content_map = scene_data["contents"]
    highlights_map = scene_data["highlightsByPath"]
    scene_meta_map = scene_data["meta"]
    medians_map = scene_data["medians"]
    ordered_paths = [clean_path(s.path) for s in display_scenes]

    char_dir = root / cfg.characters_dir
    char_bio_map: dict[str, str] = {}
    if char_dir.exists():
        for path in char_dir.glob("*.md"):
            char_bio_map[path.stem.lower()] = read_repo_text(path)

    # Reading order, not alphabetical: chapter names such as "IX. ..." sort
    # before "V. ..." as text, which put the presence chart out of order.
    chapter_labels = {s.chapter_id or s.chapter: s.chapter for s in display_scenes}
    if cfg.characters:
        char_names = [c.strip() for c in cfg.characters if c.strip()]
    elif char_dir.exists():
        char_names = [character_name_from_file(p) for p in sorted(char_dir.glob("*.md"))]
    else:
        char_names = []

    casts = {id(scene): scene_cast(scene, char_names) for scene in scenes}
    presence_data: list[dict[str, object]] = []
    for name in char_names:
        chapter_scenes = [
            sum(1 for s in scenes if (s.chapter_id or s.chapter) == chapter and name in casts[id(s)])
            for chapter in chapter_labels
        ]
        if sum(chapter_scenes) > 0:
            presence_data.append({"label": name, "data": chapter_scenes, "fill": False, "tension": 0})
    presence_data = sorted(presence_data, key=lambda row: sum(row["data"]), reverse=True)[:12]

    location_counts: Counter[str] = Counter()
    for scene in scenes:
        location_counts[scene.location] += scene.words
    top_locs = location_counts.most_common(8)

    co_occur: dict[tuple[str, str], int] = defaultdict(int)
    for scene in scenes:
        present = [name for name in char_names if name in casts[id(scene)]]
        for i, first in enumerate(present):
            for second in present[i + 1:]:
                co_occur[tuple(sorted((first, second)))] += 1
    top_pairs = sorted(co_occur.items(), key=lambda item: item[1], reverse=True)[:15]

    editor_label = _editor_label(cfg)
    if static_snapshot and goals is not None:
        # Which scenes the author cut today is not for a published copy.
        goals = dataclasses.replace(goals, ledger=None)
    progress_card = _render_progress_card(
        goals, cfg, total_words=total_words, scene_count=len(scenes),
        include_rhythm=True,
    )
    rhythm_card = ""
    recent_files_card = ""

    table_body = _scene_table_body(display_scenes, root, cfg, editor_label, analysis=False)
    # The typical ranges the page judges Variety and MTLD by, and where each
    # comes from; Settings shows and edits the same values.
    bands = lexical_bands(cfg, root)

    from .history import is_git_repo as _dashboard_is_git_repo
    from .reading_room import load_settings as load_reading_room_settings
    rr_enabled = bool(not static_snapshot and load_reading_room_settings().get("enabled", True))
    story_model_payload = story_payload(scenes, cfg)

    from .ai_mode import ai_enabled
    context = {
        # No-AI mode leaves the AI parts out. A published snapshot keeps
        # its own rules, whatever this computer's switch says.
        "ai": bool(static_snapshot) or ai_enabled(),
        "app_css": _load_app_css(),
        "app_js": _load_app_js(static_snapshot=bool(static_snapshot)),
        "scene_count": len(scenes),
        "reading_room_enabled": rr_enabled,
        "progress_card": progress_card,
        "recent_changes_card": recent_card,
        "reentry_brief_tray": reentry_brief_tray,
        "reentry_writer_card": reentry_writer_card,
        "rhythm_card": rhythm_card,
        "recent_files_card": recent_files_card,
        "table_body": table_body,
        "editor_label": editor_label,
        "contents_json": _js_json(scene_content_map),
        "bios_json": _js_json(char_bio_map),
        "meta_json": _js_json(scene_meta_map),
        "medians_json": _js_json(medians_map),
        "paths_json": _js_json(ordered_paths),
        # Each scene's marks are fetched when it opens; only their counts,
        # which the pass list shows at once, ride in the page.
        "highlights_json": "{}",
        "highlight_counts_json": _js_json(highlight_counts(highlights_map)),
        "editor_scheme_json": _js_json(cfg.editor.scheme),
        "editor_url_template_json": _js_json(cfg.editor.url_template),
        "editor_label_json": _js_json(editor_label),
        # Names "Reveal in Finder" for the computer the server runs on.
        "host_platform_json": _js_json(sys.platform),
        # Other files' text is fetched when one is opened (/repo-file). A
        # published snapshot has no server to ask, so it carries the text.
        "repo_tree_json": _js_json(tree_nodes if static_snapshot else _without_bodies(tree_nodes)),
        "sidebar_tree_json": _js_json(sidebar_nodes),
        "sidebar_managed_roots_json": _js_json([
            path.relative_to(root.resolve()).as_posix() for path in managed_repository_roots(root, cfg)
        ]),
        "sidebar_protected_paths_json": _js_json([
            path.relative_to(root.resolve()).as_posix() for path in protected_repository_paths(root, cfg)
        ]),
        "sidebar_path_warnings_json": _js_json(repository_path_warnings(root, cfg)),
        # No manuscript folder: the folder opens as plain Markdown, and the
        # book features wait for the writer to say where the book is.
        "manuscript_missing": cfg.book_setup_required or manuscript_missing(root, cfg.manuscript_subdir),
        "manuscript_path_text": cfg.manuscript_subdir,
        "book_setup_issue": cfg.book_setup_issue,
        "longform_title": cfg.longform_title,
        "longform_index_json": _js_json(cfg.longform_index),
        "repository_tree_json": _js_json(repository_nodes),
        "obsidian_index_json": _js_json(
            _obsidian_index_for_dashboard(
                root,
                allowed_paths=(
                    _collect_tree_file_paths(tree_nodes)
                    | {
                        (f"{cfg.manuscript_subdir.strip('/')}/{p}" if cfg.manuscript_subdir.strip("/") not in {"", "."} else p)
                        for p in ordered_paths
                    }
                )
                if static_snapshot
                else None,
            )
        ),
        "repo_preview_max": cfg.repo_tab.preview_max_bytes,
        "images_config_json": _js_json(
            {"mode": cfg.images.mode, "remoteInAgentOutput": cfg.images.remote_in_agent_output}
        ),
        "discuss_presets_json": _js_json(list(cfg.discuss.selection_presets)),
        # Which agent tab the dock opens on. Both tabs always exist; live
        # availability is fetched from /api/discuss/agents once the page runs.
        "discuss_default_agent_json": _js_json(cfg.discuss.agent),
        "lexical_bands_json": _js_json(bands),
        "pass_order_json": _js_json(list(PASS_NAMES)),
        "presence_chart_json": _js_json({
            # The axis already says Chapter.
            "labels": [c.removeprefix("Chapter ") for c in chapter_labels.values()], "datasets": presence_data,
        }),
        "location_chart_json": _js_json(
            {"labels": [name for name, _ in top_locs], "datasets": [{"data": [words for _, words in top_locs]}]}
        ),
        "cooccur_chart_json": _js_json(
            {
                "labels": [f"{pair[0]} + {pair[1]}" for pair, _ in top_pairs],
                "datasets": [{"label": "Shared Scenes", "data": [count for _, count in top_pairs]}],
            }
        ),
        "writing_rhythm_json": _js_json(goals.rhythm if goals is not None else {}),
        "word_stats_json": _js_json(_word_stats_payload(cfg, goals)),
        "skills_json": _js_json(_load_skills(root, cfg.skills_dir)),
        "story_json": _js_json(story_model_payload),
        "label_catalog": story_model_payload["label_catalog"],
        "session_token_json": json.dumps(session_token),
        "static_snapshot": static_snapshot,
        "snapshot_meta": snapshot_meta,
        "is_git_repo": False if static_snapshot else _dashboard_is_git_repo(root),
        # The tab names the book: the title last exported under, else its folder.
        "page_book_title": (cfg.export.title or "").strip() or root.name.replace("-", " ").replace("_", " ").title(),
        "config_json": _js_json(dataclasses.asdict(cfg)),
        # Each callout type's background per theme, and the types the
        # editor offers: GitHub's and the ones the config colours.
        "callout_css": screen_css(screen_colours(cfg.callouts)),
        "callout_types": list(dict.fromkeys([*GITHUB_TYPES, *(kind for kind, _ in cfg.callouts)])),
        "cfg": cfg,
        "bands": bands,
        "config_exists": (root / ".proseview.yaml").exists(),
        "repo_root_json": _js_json(str(root.resolve())),
        "yaml_editor_url": _editor_url(cfg, str((root / ".proseview.yaml").resolve())),
    }
    return _render_template("index.html.j2", **context)


def _load_skills(root: Path, skills_subdir: str = ".proseview/skills") -> list[dict]:
    skills_dir = root / skills_subdir
    if not skills_dir.exists():
        return []

    def _parse_yaml_block(text: str) -> dict:
        """Parse a simple nested YAML block (one level of indentation only)."""
        result: dict = {}
        section: str | None = None
        for line in text.splitlines():
            top = re.match(r'^(\w[\w-]*):\s*$', line)
            if top:
                section = top.group(1)
                result[section] = {}
                continue
            nested = re.match(r'^  (\w[\w_-]*):\s*"?(.*?)"?\s*$', line)
            if nested and section and isinstance(result.get(section), dict):
                result[section][nested.group(1)] = nested.group(2)
                continue
            flat = re.match(r'^(\w[\w-]*):\s*(.+)$', line)
            if flat:
                result[flat.group(1)] = flat.group(2).strip().strip('"')
        return result

    skills = []
    for skill_dir in sorted(skills_dir.iterdir()):
        if not skill_dir.is_dir():
            continue
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.exists():
            continue
        raw = read_repo_text(skill_md)
        fm_match = re.match(r'^---\n(.*?)\n---', raw, re.DOTALL)
        name = skill_dir.name
        if fm_match:
            fm = _parse_yaml_block(fm_match.group(1))
            name = fm.get("name", name)

        display_name = name
        short_description = ""
        default_prompt = ""
        openai_yaml = skill_dir / "agents" / "openai.yaml"
        if openai_yaml.exists():
            oy = _parse_yaml_block(read_repo_text(openai_yaml))
            iface = oy.get("interface", {})
            if isinstance(iface, dict):
                display_name = iface.get("display_name", display_name)
                short_description = iface.get("short_description", short_description)
                default_prompt = iface.get("default_prompt", default_prompt)

        skills.append({
            "name": name,
            "display_name": display_name,
            "short_description": short_description,
            "default_prompt": default_prompt,
            "type": "snippet" if name.startswith("snippet-") else "scene",
        })
    return skills
