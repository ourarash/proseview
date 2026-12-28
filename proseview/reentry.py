"""Inviting re-entry context, deterministic hero scene selection, and cached briefs."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import Config
from .history import _run_git, is_git_repo
from .lexical import paragraph_blocks, prose_only
from .repo import read_repo_text
from .scenes import NOTE_RE, TODO_RE, SceneStats, extract_scene_text, split_frontmatter


def _clean_scene_path(path: Path, cfg: Config) -> str:
    prefix = cfg.manuscript_subdir.strip("/") + "/"
    text = path.as_posix()
    return text[len(prefix):] if prefix != "./" and text.startswith(prefix) else text


def _latest_git_scene_path(root: Path, scene_paths: set[str], cfg: Config) -> str:
    """Return the most recently committed scene path from git log, or ``""``."""
    if not scene_paths or not is_git_repo(root):
        return ""
    code, out, _ = _run_git(root, ["log", "-n", "60", "--name-only", "--pretty=format:"])
    if code != 0 or not out:
        return ""
    prefix = cfg.manuscript_subdir.strip("/") + "/"
    for line in out.splitlines():
        rel = line.strip()
        if not rel:
            continue
        key = rel[len(prefix):] if prefix != "./" and rel.startswith(prefix) else rel
        if key in scene_paths:
            return key
    return ""


def _scene_mtime(root: Path, scene: SceneStats) -> float:
    try:
        return (root / scene.path).stat().st_mtime
    except OSError:
        return 0.0


def select_hero_scene(
    scenes: list[SceneStats],
    recent_entries: list[dict[str, object]],
    root: Path,
    cfg: Config,
    *,
    display_scenes: list[SceneStats] | None = None,
) -> tuple[SceneStats | None, str]:
    """Select the primary re-entry scene and its ISO/date modified timestamp.

    Order of precedence when *recent_entries* has no scene within 7 days:
    1. Newest file ``mtime`` on disk, when mtimes differ (an uncommitted edit
       beats an older commit).
    2. Latest scene touched in git history, when mtimes tie (``git clone``).
    3. Last non-``done`` scene in book order, falling back to the final scene.
    """
    if not scenes:
        return None, ""
    ordered = list(display_scenes) if display_scenes else list(scenes)
    by_key = {_clean_scene_path(s.path, cfg): s for s in ordered}

    for entry in recent_entries:
        scene_path = str(entry.get("scene_path") or "")
        if entry.get("is_scene") and scene_path in by_key:
            return by_key[scene_path], str(entry.get("modified_at") or "")

    # File times say which scene was last worked on, committed or not. Only
    # when they all tie (a fresh clone or checkout) does git history decide.
    mtimes = [(s, _scene_mtime(root, s)) for s in ordered]
    values = [mt for _, mt in mtimes if mt > 0]
    if values and (max(values) - min(values)) >= 2.0:
        hero, mtime = max(mtimes, key=lambda item: item[1])
        mod_iso = datetime.fromtimestamp(mtime).astimezone().isoformat(timespec="seconds")
        return hero, mod_iso

    git_key = _latest_git_scene_path(root, set(by_key), cfg)
    if git_key and git_key in by_key:
        hero = by_key[git_key]
        mtime = _scene_mtime(root, hero)
        mod_iso = datetime.fromtimestamp(mtime).astimezone().isoformat(timespec="seconds") if mtime > 0 else ""
        return hero, mod_iso

    non_done = [s for s in ordered if s.status.lower() != "done"]
    hero = non_done[-1] if non_done else ordered[-1]
    mtime = _scene_mtime(root, hero)
    mod_iso = datetime.fromtimestamp(mtime).astimezone().isoformat(timespec="seconds") if mtime > 0 else ""
    return hero, mod_iso


_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_EMPH_RE = re.compile(r"(\*\*|__|\*|_|`|~~)")


def _plain_excerpt_text(text: str) -> str:
    cleaned = _MD_LINK_RE.sub(r"\1", text)
    cleaned = _MD_EMPH_RE.sub("", cleaned)
    cleaned = re.sub(r"^#{1,6}\s+", "", cleaned, flags=re.MULTILINE)
    return " ".join(cleaned.split())


def extract_closing_excerpt(
    scene: SceneStats,
    max_words: int = 145,
    max_paragraphs: int = 4,
) -> str:
    """Return the last ~120-150 words of clean prose from *scene*, keeping paragraphs."""
    prose = prose_only(scene.text).strip()
    if not prose:
        return ""
    blocks = paragraph_blocks(prose)
    if not blocks:
        return ""
    chosen: list[str] = []
    total_words = 0
    for block in reversed(blocks):
        cleaned = _plain_excerpt_text(block)
        if not cleaned:
            continue
        words = cleaned.split()
        if not chosen:
            if len(words) > max_words:
                chosen.append("\u2026" + " ".join(words[-max_words:]))
                break
            chosen.append(cleaned)
            total_words += len(words)
        elif total_words + len(words) <= max_words:
            chosen.append(cleaned)
            total_words += len(words)
        else:
            remaining = max_words - total_words
            if remaining >= 12:
                chosen.append("\u2026" + " ".join(words[-remaining:]))
            break
        if len(chosen) >= max_paragraphs or total_words >= max_words:
            break
    chosen.reverse()
    return "\n\n".join(chosen)


def extract_last_breadcrumb(scene: SceneStats) -> tuple[str, str, bool] | None:
    """Return ``(kind, text, in_tail)`` for the last NOTE or TODO in *scene*."""
    from .obsidian import iter_percent_comment_blocks, parse_comment_prefix

    txt = scene.text or ""
    matches: list[tuple[int, int, str, str]] = []
    for match in NOTE_RE.finditer(txt):
        text = " ".join(match.group(2).split())
        if text:
            matches.append((match.start(), match.end(), "NOTE", text))
    for match in TODO_RE.finditer(txt):
        text = " ".join(match.group(1).split())
        if text:
            matches.append((match.start(), match.end(), "TODO", text))
    for start, end, inner in iter_percent_comment_blocks(txt):
        kind, _tag, body = parse_comment_prefix(inner)
        if kind in {"todo", "note"}:
            text = " ".join(body.split())
            if text:
                matches.append((start, end, kind.upper(), text))

    if matches:
        matches.sort(key=lambda item: item[0])
        start, _end, kind, text = matches[-1]
        paras = paragraph_blocks(txt)
        tail_cutoff = 0
        if len(paras) >= 2:
            idx = txt.rfind(paras[-2])
            if idx >= 0:
                tail_cutoff = idx
        elif paras:
            idx = txt.rfind(paras[-1])
            if idx >= 0:
                tail_cutoff = idx
        return kind, text, start >= tail_cutoff

    if scene.todos:
        first = scene.todos[-1]
        text = str(first.get("text") or "").strip() if isinstance(first, dict) else ""
        if text:
            return "TODO", text, False
    return None


def scene_job_line(scene: SceneStats) -> tuple[str, str]:
    """Return ``(goal, conflict)`` from frontmatter when set."""
    fm = scene.frontmatter if isinstance(scene.frontmatter, dict) else {}
    goal = str(fm.get("goal") or "").strip()
    conflict = str(fm.get("conflict") or "").strip()
    return goal, conflict


def format_chapter_label(chapter: str) -> str:
    clean = str(chapter or "").strip()
    if not clean:
        return ""
    m = re.fullmatch(r"(?:ch(?:apter)?[-_ ]?)?0*(\d+)", clean, re.IGNORECASE)
    return f"Chapter {m.group(1)}" if m else clean


def select_quick_todo_scene(
    scenes: list[SceneStats],
    cfg: Config,
    *,
    exclude_path: str = "",
) -> dict[str, object] | None:
    """Find the shortest scene with an open TODO or stub length (< 200 words)."""
    candidates: list[tuple[tuple[int, int, int], SceneStats]] = []
    for idx, scene in enumerate(scenes):
        rel = _clean_scene_path(scene.path, cfg)
        if exclude_path and rel == exclude_path:
            continue
        has_todo = bool(scene.todos)
        is_stub = scene.words < 200
        if not (has_todo or is_stub):
            continue
        # Prefer scenes with TODOs first, then shortest word count, then book order.
        rank = (0 if has_todo else 1, scene.words, idx)
        candidates.append((rank, scene))
    if not candidates:
        return None
    _, best = min(candidates, key=lambda item: item[0])
    rel = _clean_scene_path(best.path, cfg)
    return {
        "scene_path": rel,
        "title": best.title,
        "chapter": format_chapter_label(best.chapter),
        "words": best.words,
        "todo_count": len(best.todos),
    }


def select_reentry_alternatives(
    scenes: list[SceneStats],
    entries: list[dict[str, object]],
    cfg: Config,
    *,
    exclude_path: str = "",
    limit: int = 3,
) -> list[dict[str, object]]:
    """Return up to *limit* useful jump targets (quick TODO, next scene, recent/open)."""
    if not scenes or limit <= 0:
        return []
    by_rel: dict[str, tuple[int, SceneStats]] = {
        _clean_scene_path(s.path, cfg): (idx, s) for idx, s in enumerate(scenes)
    }
    seen: set[str] = {exclude_path} if exclude_path else set()
    items: list[dict[str, object]] = []

    def _add(
        scene: SceneStats,
        *,
        badge: str,
        meta: str,
        focus_breadcrumb: bool = False,
        modified_at: str = "",
    ) -> None:
        rel = _clean_scene_path(scene.path, cfg)
        if rel in seen or len(items) >= limit:
            return
        seen.add(rel)
        items.append({
            "scene_path": rel,
            "title": scene.title,
            "chapter": format_chapter_label(scene.chapter),
            "badge": badge,
            "meta": meta,
            "focus_breadcrumb": focus_breadcrumb,
            "modified_at": modified_at,
        })

    def _todo_meta(scene: SceneStats) -> str:
        n = len(scene.todos)
        if n:
            return f"{n} TODO" if n == 1 else f"{n} TODOs"
        return f"{scene.words:,} words" if scene.words else "Blank page"

    quick = select_quick_todo_scene(scenes, cfg, exclude_path=exclude_path)
    if quick is not None:
        q_pair = by_rel.get(str(quick["scene_path"]))
        if q_pair is not None:
            q_scene = q_pair[1]
            _add(
                q_scene,
                badge="Quick TODO" if q_scene.todos else "Quick stub",
                meta=_todo_meta(q_scene),
                focus_breadcrumb=True,
            )

    if exclude_path in by_rel and len(items) < limit:
        hero_idx = by_rel[exclude_path][0]
        neighbor: tuple[SceneStats, str] | None = None
        for idx, badge in ((hero_idx + 1, "Next scene"), (hero_idx - 1, "Prev scene")):
            if 0 <= idx < len(scenes):
                cand = scenes[idx]
                if _clean_scene_path(cand.path, cfg) not in seen:
                    neighbor = (cand, badge)
                    break
        if neighbor is not None:
            cand, badge = neighbor
            meta = f"{cand.words:,} words" if cand.words else "Blank page"
            if cand.todos:
                meta += f" \u00b7 {len(cand.todos)} {'TODO' if len(cand.todos) == 1 else 'TODOs'}"
            _add(cand, badge=badge, meta=meta)

    for entry in entries:
        if len(items) >= limit:
            break
        rel = str(entry.get("scene_path") or "")
        if not (entry.get("is_scene") and rel) or rel in seen:
            continue
        pair = by_rel.get(rel)
        if pair is None:
            continue
        scene = pair[1]
        _add(
            scene,
            badge="Also recent",
            meta=f"{scene.words:,} words" if scene.words else "Blank page",
            modified_at=str(entry.get("modified_at") or ""),
        )

    if len(items) < limit:
        todo_cands = [
            s for s in scenes
            if _clean_scene_path(s.path, cfg) not in seen and s.todos
        ]
        todo_cands.sort(key=lambda s: (-len(s.todos), s.words))
        for cand in todo_cands:
            if len(items) >= limit:
                break
            _add(cand, badge="Open TODOs", meta=_todo_meta(cand), focus_breadcrumb=True)

    if len(items) < limit:
        for cand in scenes:
            if len(items) >= limit:
                break
            if _clean_scene_path(cand.path, cfg) in seen:
                continue
            if cand.status.lower() != "done":
                meta = f"{cand.words:,} words" if cand.words else "Blank page"
                _add(cand, badge="In progress", meta=meta)

    return items


#: Bump when the brief's prompt or schema changes, so older briefs are redone.
BRIEF_VERSION = "3"


def compute_reentry_hash(hero_scene_path: str, hero_raw_text: str, prev_scene_tail: str) -> str:
    """Content hash across hero scene, preceding scene tail and brief version."""
    payload = "\0".join([BRIEF_VERSION, hero_scene_path, hero_raw_text, prev_scene_tail])
    return hashlib.sha256(payload.encode("utf-8", errors="replace")).hexdigest()


def reentry_cache_dir(repo_root: Path) -> Path:
    return repo_root / ".proseview" / "reentry"


def reentry_cache_path(repo_root: Path, rel_path: str) -> Path:
    digest = hashlib.sha256(rel_path.encode("utf-8")).hexdigest()[:16]
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", Path(rel_path).stem).strip("_")[:32] or "scene"
    return reentry_cache_dir(repo_root) / f"{slug}-{digest}.json"


def load_cached_reentry_brief(
    repo_root: Path,
    rel_path: str,
    expected_hash: str,
) -> dict[str, Any] | None:
    """Load cached brief only if its content hash matches *expected_hash*."""
    path = reentry_cache_path(repo_root, rel_path)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("content_hash") != expected_hash:
        return None
    return data


def save_cached_reentry_brief(repo_root: Path, rel_path: str, data: dict[str, Any]) -> None:
    cache_file = reentry_cache_path(repo_root, rel_path)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(cache_file)


def _normalize_ws_and_quotes(text: str) -> str:
    normalized = text.replace("\u2018", "'").replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"')
    return " ".join(normalized.split()).lower()


def verify_grounded_push(
    push: Any,
    scenes: list[SceneStats],
    cfg: Config,
) -> dict[str, str] | None:
    """Verify ``grounded_push`` so own-line quotes only survive verbatim matches."""
    if not isinstance(push, dict):
        return None
    kind = str(push.get("type") or "").strip().lower()
    note = " ".join(str(push.get("note") or "").split())
    quote = " ".join(str(push.get("quote") or "").split())
    scene_path = str(push.get("scene_path") or "").strip()

    if kind == "own_line":
        if not quote or len(quote) < 12:
            return None
        needle = _normalize_ws_and_quotes(quote)
        matched_scene: SceneStats | None = None
        for scene in scenes:
            rel = _clean_scene_path(scene.path, cfg)
            if scene_path and rel != scene_path:
                continue
            if needle in _normalize_ws_and_quotes(prose_only(scene.text)):
                matched_scene = scene
                break
        if matched_scene is None:
            for scene in scenes:
                if needle in _normalize_ws_and_quotes(prose_only(scene.text)):
                    matched_scene = scene
                    break
        if matched_scene is None:
            return None
        return {
            "type": "own_line",
            "quote": quote,
            "scene_path": _clean_scene_path(matched_scene.path, cfg),
            "scene_title": matched_scene.title,
            "chapter": format_chapter_label(matched_scene.chapter),
            "note": note or "You wrote that—trust that voice.",
        }

    if kind == "craft_nudge" and note:
        return {
            "type": "craft_nudge",
            "quote": "",
            "scene_path": "",
            "scene_title": "",
            "chapter": "",
            "note": note,
        }
    return None


def _preceding_scene(
    hero_rel: str,
    scenes: list[SceneStats],
    cfg: Config,
) -> SceneStats | None:
    for idx, scene in enumerate(scenes):
        if _clean_scene_path(scene.path, cfg) == hero_rel:
            return scenes[idx - 1] if idx > 0 else None
    return None


def hero_context_hash(
    repo_root: Path,
    hero_rel: str,
    scenes: list[SceneStats],
    cfg: Config,
) -> tuple[str, SceneStats | None, SceneStats | None, str, str]:
    """Return ``(content_hash, hero_scene, prev_scene, hero_raw, prev_tail)``."""
    hero_scene = next((s for s in scenes if _clean_scene_path(s.path, cfg) == hero_rel), None)
    if hero_scene is None:
        return "", None, None, "", ""
    hero_raw = read_repo_text(repo_root / hero_scene.path)
    prev_scene = _preceding_scene(hero_rel, scenes, cfg)
    prev_tail = ""
    if prev_scene is not None:
        prev_prose = prose_only(prev_scene.text).strip()
        prev_blocks = paragraph_blocks(prev_prose)
        prev_tail = "\n\n".join(prev_blocks[-3:]) if prev_blocks else ""
    digest = compute_reentry_hash(hero_rel, hero_raw, prev_tail)
    return digest, hero_scene, prev_scene, hero_raw, prev_tail


def get_cached_reentry_state(
    repo_root: Path,
    hero_rel: str,
    scenes: list[SceneStats],
    cfg: Config,
) -> dict[str, Any]:
    """Return current cache state for *hero_rel* without invoking an agent."""
    digest, hero_scene, _, _, _ = hero_context_hash(repo_root, hero_rel, scenes, cfg)
    if hero_scene is None:
        return {"ok": False, "has_brief": False, "brief": None, "content_hash": ""}
    cached = load_cached_reentry_brief(repo_root, hero_rel, digest)
    if cached and isinstance(cached.get("brief"), dict):
        brief = dict(cached["brief"])
        brief["grounded_push"] = verify_grounded_push(brief.get("grounded_push"), scenes, cfg)
        return {"ok": True, "has_brief": True, "brief": brief, "content_hash": digest}
    return {"ok": True, "has_brief": False, "brief": None, "content_hash": digest}


def build_reentry_prompt(
    hero_rel: str,
    hero_raw: str,
    hero_scene: SceneStats,
    prev_scene: SceneStats | None,
    prev_tail: str,
) -> str:
    """Build the read-only structured JSON prompt for the ``reentry`` skill."""
    from .discuss import default_skill_body

    skill_instructions = default_skill_body("reentry").strip()
    fm_dict, body = split_frontmatter(hero_raw)
    fm_summary = "\n".join(f"{k}: {v}" for k, v in fm_dict.items() if v not in (None, "", [])) or "(none)"
    body_prose = extract_scene_text(body)
    body_words = body_prose.split()
    tail_excerpt = " ".join(body_words[-650:]) if len(body_words) > 650 else body_prose

    prev_section = "(This is the opening scene of the manuscript.)"
    if prev_scene is not None and prev_tail:
        prev_section = f"Preceding scene ({prev_scene.title}):\n{prev_tail}"

    notes_lines = [f"- NOTE: {n['text']}" for n in hero_scene.notes if isinstance(n, dict) and n.get("text")]
    todos_lines = [f"- TODO: {t['text']}" for t in hero_scene.todos if isinstance(t, dict) and t.get("text")]
    annotations = "\n".join(notes_lines + todos_lines) or "(none)"

    return (
        f"{skill_instructions}\n\n"
        f"Hero scene path: {hero_rel}\n"
        f"Hero scene title: {hero_scene.title}\n"
        f"Frontmatter:\n{fm_summary}\n\n"
        f"Open NOTE/TODO breadcrumbs:\n{annotations}\n\n"
        f"{prev_section}\n\n"
        f"Hero scene trailing draft:\n{tail_excerpt}\n\n"
        "Return ONLY valid JSON matching this schema (no markdown fences, no extra prose):\n"
        "{\n"
        '  "where_you_are": "2 crisp sentences on the current moment and why it matters",\n'
        '  "start_here": "1 concrete first move to resume drafting",\n'
        '  "sparks": [\n'
        '    {"label": "Short label", "text": "2-sentence concrete next story beat (not prose)"}\n'
        "  ],\n"
        '  "grounded_push": {\n'
        '    "type": "own_line",\n'
        '    "quote": "Exact verbatim sentence from the hero scene above",\n'
        '    "scene_path": "' + hero_rel + '",\n'
        '    "note": "Brief grounded encouragement"\n'
        "  }\n"
        "}\n"
    )


def _normalize_brief_payload(
    parsed: dict[str, Any],
    scenes: list[SceneStats],
    cfg: Config,
) -> dict[str, Any]:
    where = " ".join(str(parsed.get("where_you_are") or "").split())
    start_here = " ".join(str(parsed.get("start_here") or "").split())
    raw_sparks = parsed.get("sparks") if isinstance(parsed.get("sparks"), list) else []
    sparks: list[dict[str, str]] = []
    for item in raw_sparks[:3]:
        if not isinstance(item, dict):
            continue
        label = " ".join(str(item.get("label") or "").split())[:40]
        text = " ".join(str(item.get("text") or "").split())
        if text:
            sparks.append({"label": label or f"Option {len(sparks) + 1}", "text": text})
    push = verify_grounded_push(parsed.get("grounded_push"), scenes, cfg)
    return {
        "where_you_are": where,
        "start_here": start_here,
        "sparks": sparks,
        "grounded_push": push,
    }


def _parse_reentry_json(raw_text: str, agent: str = "agent") -> dict[str, Any]:
    """Parse a JSON object returned by an agent, stripping markdown code fences."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError(f"Agent '{agent}' returned empty re-entry brief.")
    candidates: list[str] = []
    for block in re.findall(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE):
        if "{" in block:
            candidates.append(block.strip())
    brace_match = re.search(r"\{[\s\S]*\}", text)
    if brace_match:
        candidates.append(brace_match.group(0))
    candidates.append(text)
    for cand in candidates:
        try:
            parsed = json.loads(cand, strict=False)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    try:
        import json_repair

        for cand in candidates:
            try:
                parsed = json_repair.loads(cand)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    except ImportError:
        pass
    raise ValueError(f"Agent '{agent}' output did not contain a valid JSON object.")


def generate_reentry_brief(
    repo_root: Path,
    hero_rel: str,
    *,
    agent: str = "",
    model: str = "",
    discuss_manager: Any = None,
    scenes: list[SceneStats] | None = None,
    cfg: Config | None = None,
) -> dict[str, Any]:
    """Generate and cache a structured re-entry brief using the configured agent."""
    from .discuss import _OneOff
    from .scenes import collect_scene_stats, filter_scenes, sort_scenes

    cfg = cfg or Config.load(repo_root)
    if scenes is None:
        raw_scenes = collect_scene_stats(repo_root, cfg.manuscript_subdir, lexical=False)
        scenes = sort_scenes(filter_scenes(raw_scenes, "all", cfg), "path", False)

    content_hash, hero_scene, prev_scene, hero_raw, prev_tail = hero_context_hash(
        repo_root, hero_rel, scenes, cfg,
    )
    if hero_scene is None:
        raise FileNotFoundError(f"Scene not found: {hero_rel}")

    cached = load_cached_reentry_brief(repo_root, hero_rel, content_hash)
    if cached and isinstance(cached.get("brief"), dict):
        brief = dict(cached["brief"])
        brief["grounded_push"] = verify_grounded_push(brief.get("grounded_push"), scenes, cfg)
        return {"ok": True, "cached": True, "brief": brief, "content_hash": content_hash}

    chosen_agent = (agent or cfg.beatmap.agent or "claude").strip().lower()
    if discuss_manager is None or not hasattr(discuss_manager, "_client_for"):
        raise RuntimeError("No discuss manager available to run reentry brief.")
    client = discuss_manager._client_for(chosen_agent)
    if not client:
        raise RuntimeError(f"Agent '{chosen_agent}' client could not be started.")

    prompt = build_reentry_prompt(hero_rel, hero_raw, hero_scene, prev_scene, prev_tail)
    thread_params: dict[str, Any] = {
        "cwd": str(repo_root),
        "approvalPolicy": "never",
        "ephemeral": True,
    }
    if chosen_agent == "codex":
        thread_params["config"] = {"project_doc_max_bytes": 0}
    elif chosen_agent == "claude":
        thread_params["settingSources"] = ["user"]

    started = client.request("thread/start", thread_params)
    thread = started.get("thread") if isinstance(started.get("thread"), dict) else {}
    thread_id = str(thread.get("id") or "")
    if not thread_id:
        raise RuntimeError(f"Failed to start thread for agent '{chosen_agent}'.")

    turn_params: dict[str, Any] = {
        "threadId": thread_id,
        "input": [{"type": "text", "text": prompt}],
        "cwd": str(repo_root),
        "approvalPolicy": "never",
        "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
        "mayWrite": False,
    }
    if model:
        turn_params["model"] = model

    key = discuss_manager._thread_key(chosen_agent, thread_id)
    holder = _OneOff()
    discuss_manager._one_offs[key] = holder
    try:
        client.request("turn/start", turn_params)
        if not holder.done.wait(timeout=90.0):
            raise TimeoutError(f"Agent '{chosen_agent}' timed out generating re-entry brief.")
        raw_output = (holder.text or holder.draft or "").strip()
        if not raw_output:
            raise RuntimeError(f"Agent '{chosen_agent}' returned empty re-entry brief.")
        parsed = _parse_reentry_json(raw_output, agent=chosen_agent)
        brief = _normalize_brief_payload(parsed, scenes, cfg)
        record = {
            "scene_path": hero_rel,
            "content_hash": content_hash,
            "agent": chosen_agent,
            "brief": brief,
        }
        save_cached_reentry_brief(repo_root, hero_rel, record)
        return {"ok": True, "cached": False, "brief": brief, "content_hash": content_hash}
    finally:
        discuss_manager._one_offs.pop(key, None)
        discard = getattr(client, "discard_ephemeral_thread", None)
        if callable(discard):
            try:
                discard(thread_id)
            except Exception:
                pass
