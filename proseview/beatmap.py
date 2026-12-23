"""Scene Beat Map generation, caching, source anchoring, and validation.

Visual Beat Map provides an abstract progression overview of a scene:
- Sequenced narrative beats with estimated dramatic tension curve.
- Ordered moments (dialogue, action, silent reaction, interiority) with sequential numbering.
- Verbatim source references anchored to exact paragraphs and quote substrings.
- SHA-256 scene revision hash for on-demand invalidation and stale detection.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import Config
from .lexical import paragraph_blocks, prose_only
from .repo import atomic_write_text, read_repo_text
from .scenes import extract_scene_text, resolve_manuscript_dir, split_frontmatter


BEATMAP_SCHEMA_VERSION = 1
#: How long an agent may take to map a scene. A real agent needs well over
#: 25 seconds for a scene of a few thousand words.
BEATMAP_AGENT_TIMEOUT = 300.0

_active_beatmap_jobs: dict[str, dict[str, Any]] = {}
_active_beatmap_lock = threading.Lock()


def get_beatmap_generation_status(repo_root: Path, rel_path: str) -> dict[str, Any]:
    """Return live status of an ongoing beat map generation job, if any."""
    clean_path = str(Path(rel_path)).replace("\\", "/")
    job_key = f"{repo_root.resolve()}:{clean_path}"
    with _active_beatmap_lock:
        job = _active_beatmap_jobs.get(job_key)
        if not job:
            return {"active": False, "scene_path": clean_path}
        holder = job.get("holder")
        elapsed = time.time() - float(job.get("started_at", time.time()))
        tokens_started = bool(holder and holder.first_token is not None)
        draft_len = len(holder.draft) if holder and holder.draft else 0
        progress_text = holder.progress if holder and holder.progress else ""
        return {
            "active": True,
            "scene_path": clean_path,
            "agent": job.get("agent", "agent"),
            "elapsed_seconds": int(elapsed),
            "word_count": job.get("word_count", 0),
            "total_paragraphs": job.get("total_paragraphs", 0),
            "tokens_started": tokens_started,
            "draft_length": draft_len,
            "progress_text": progress_text.strip(),
        }


def compute_scene_hash(text: str) -> str:
    """Compute sha256 checksum of raw scene text."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def beatmap_cache_dir(repo_root: Path) -> Path:
    """Return the directory where cached beatmaps are persisted."""
    return repo_root / ".proseview" / "beatmaps"


def beatmap_cache_path(repo_root: Path, rel_path: str) -> Path:
    """Return the persistent JSON cache path for a scene's beatmap."""
    clean_rel = str(Path(rel_path)).replace("\\", "/")
    stem = hashlib.sha256(clean_rel.encode("utf-8")).hexdigest()[:16]
    return beatmap_cache_dir(repo_root) / f"{stem}.json"


def load_cached_beatmap(repo_root: Path, rel_path: str) -> dict[str, Any] | None:
    """Load a previously saved beatmap from disk, or return None if missing/corrupt."""
    path = beatmap_cache_path(repo_root, rel_path)
    if not path.is_file():
        return None
    try:
        raw = read_repo_text(path)
        data = json.loads(raw)
        if isinstance(data, dict) and data.get("schema_version") == BEATMAP_SCHEMA_VERSION:
            if not data.get("map_version"):
                data["map_version"] = f"bm_{uuid.uuid4().hex[:12]}"
            return data
    except Exception:
        pass
    return None


def save_cached_beatmap(repo_root: Path, rel_path: str, data: dict[str, Any]) -> None:
    """Save beatmap to disk atomically."""
    cache_dir = beatmap_cache_dir(repo_root)
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = beatmap_cache_path(repo_root, rel_path)
    atomic_write_text(target, json.dumps(data, indent=2, ensure_ascii=False))


def delete_cached_beatmap(repo_root: Path, rel_path: str) -> bool:
    """Delete the cached beatmap for a scene if it exists. Returns True if deleted."""
    path = beatmap_cache_path(repo_root, rel_path)
    if path.is_file():
        try:
            path.unlink(missing_ok=True)
            return True
        except Exception:
            return False
    return False


VALID_MOMENT_TYPES = {"dialogue", "action", "silent_reaction", "interiority"}


def _normalize_prose_for_matching(text: str) -> str:
    """Normalize whitespace and quotation marks for robust anchor matching."""
    t = text.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    t = t.replace("—", "-").replace("–", "-").replace("…", "...")
    return " ".join(t.split())


def validate_beatmap_anchors(beatmap: dict[str, Any], raw_scene_text: str) -> dict[str, Any]:
    """Validate beat and moment source anchors against the live scene text.

    Sets 'stale' to True if the current file content does not match the
    analyzed_revision_hash. For every moment, verifies whether its exact_quote
    is an exact substring of the referenced paragraph.
    Also validates and sanitizes the schema of beats and moments to prevent
    unvalidated data or script injection.
    """
    current_hash = compute_scene_hash(raw_scene_text)
    analyzed_hash = beatmap.get("analyzed_revision_hash", "")
    is_stale = (current_hash != analyzed_hash)
    beatmap["stale"] = is_stale

    _fm, body = split_frontmatter(raw_scene_text)
    prose = prose_only(extract_scene_text(body))
    paras = paragraph_blocks(prose)
    total_paras = max(1, len(paras))

    beats = beatmap.get("beats", [])
    if beats:
        def _safe_beat_order(b: Any, default: int) -> int:
            try:
                return int(b.get("order"))
            except (ValueError, TypeError, AttributeError):
                return default

        for b_idx, beat in enumerate(beats):
            beat["order"] = _safe_beat_order(beat, b_idx + 1)

        beats.sort(key=lambda b: _safe_beat_order(b, 0))

        for b_idx, beat in enumerate(beats):
            clean_b_id = re.sub(r'[^a-zA-Z0-9_-]', '', str(beat.get("id") or f"beat-{beat['order']}"))
            beat["id"] = clean_b_id or f"beat-{beat['order']}"
            beat["title"] = str(beat.get("title") or "Beat").strip()[:120]
            beat["summary"] = str(beat.get("summary") or "").strip()[:1000]
            try:
                beat["estimated_tension"] = max(0, min(100, int(round(float(beat.get("estimated_tension", 50))))))
            except (ValueError, TypeError):
                beat["estimated_tension"] = 50
            beat["is_turning_point"] = bool(beat.get("is_turning_point", False))

            moment_paras: list[int] = []
            for m_idx, moment in enumerate(beat.get("moments", [])):
                try:
                    moment["order"] = int(moment.get("order"))
                except (ValueError, TypeError):
                    moment["order"] = m_idx + 1
                clean_m_id = re.sub(r'[^a-zA-Z0-9_-]', '', str(moment.get("id") or f"m-{moment['order']:02d}"))
                moment["id"] = clean_m_id or f"m-{moment['order']:02d}"

                # Validate moment type against allowlist to prevent arbitrary strings / XSS
                raw_type = str(moment.get("type") or "").strip().lower()
                clean_type = re.sub(r'[^a-z0-9_-]', '', raw_type)
                if clean_type in VALID_MOMENT_TYPES:
                    moment["type"] = clean_type
                else:
                    moment["type"] = "action"

                if moment.get("speaker") is not None:
                    moment["speaker"] = str(moment["speaker"]).strip()[:80]
                moment["text"] = str(moment.get("text") or "").strip()[:500]

                source_ref = moment.get("source_ref") or {}
                para_idx = source_ref.get("paragraph")
                raw_quote = str(source_ref.get("exact_quote") or "").strip()
                # Clean any truncation artifacts
                quote = raw_quote.replace("\n… output truncated by Prosview …", "").replace("… output truncated by Prosview …", "").strip()
                source_ref["exact_quote"] = quote

                valid = False
                norm_q = _normalize_prose_for_matching(quote) if quote else ""
                if isinstance(para_idx, int) and 0 <= para_idx < len(paras):
                    p_text = paras[para_idx]
                    if norm_q and (quote in p_text or norm_q in _normalize_prose_for_matching(p_text)):
                        valid = True
                    elif not quote:
                        valid = True

                # If paragraph shifted slightly due to edits, scene breaks, etc., check other paragraphs
                if not valid and norm_q:
                    for idx, p_text in enumerate(paras):
                        if quote in p_text or norm_q in _normalize_prose_for_matching(p_text):
                            valid = True
                            source_ref["paragraph"] = idx
                            para_idx = idx
                            break

                moment["valid_anchor"] = valid
                source_ref["valid_anchor"] = valid
                moment["source_ref"] = source_ref
                if isinstance(para_idx, int) and 0 <= para_idx < total_paras:
                    moment_paras.append(para_idx)

            # Determine start_paragraph and end_paragraph
            try:
                start_p = int(beat.get("start_paragraph"))
            except (ValueError, TypeError):
                start_p = min(moment_paras) if moment_paras else (beats[b_idx - 1]["end_paragraph"] + 1 if b_idx > 0 else 0)

            try:
                end_p = int(beat.get("end_paragraph"))
            except (ValueError, TypeError):
                end_p = max(moment_paras) if moment_paras else start_p

            start_p = max(0, min(total_paras - 1, start_p))
            end_p = max(start_p, min(total_paras - 1, end_p))
            beat["start_paragraph"] = start_p
            beat["end_paragraph"] = end_p

        # Pass 2: Ensure full continuous coverage across all scene paragraphs
        if beats[0]["start_paragraph"] > 0:
            beats[0]["start_paragraph"] = 0

        for b_idx in range(len(beats) - 1):
            curr_b = beats[b_idx]
            next_b = beats[b_idx + 1]
            if curr_b["end_paragraph"] < next_b["start_paragraph"] - 1:
                curr_b["end_paragraph"] = next_b["start_paragraph"] - 1
            elif curr_b["end_paragraph"] >= next_b["start_paragraph"]:
                if curr_b["end_paragraph"] < total_paras - 1:
                    next_b["start_paragraph"] = max(next_b["start_paragraph"], curr_b["end_paragraph"] + 1)
                    if next_b["end_paragraph"] < next_b["start_paragraph"]:
                        next_b["end_paragraph"] = next_b["start_paragraph"]

        # Ensure the final beat covers through to the very last paragraph of the scene
        if beats[-1]["end_paragraph"] < total_paras - 1:
            beats[-1]["end_paragraph"] = total_paras - 1

    _sanitize_threads_and_links(beatmap)
    return beatmap


def _sanitize_threads_and_links(beatmap: dict[str, Any]) -> None:
    """Keep only well-formed threads and setup-payoff links that name real beats.

    Both are optional: maps made before they existed have neither, and the
    Flow view draws a plain line of beats.
    - threads: [{"name": str, "beats": [order, ...], "summary": str,
      "notes": {order: str}}], a storyline running through some beats (a
      background errand, another character's agenda). summary and notes are
      optional: one sentence on the thread, and a phrase per beat on what
      happens to it there.
    - links: [{"from": order, "to": order, "label": str, "from_moment": m,
      "to_moment": m}], a setup in one beat paid off in a later one. The
      moment numbers are optional and name the moments that plant and pay it
      off; one that is not a moment of its beat is dropped.
    """
    orders = {b.get("order") for b in beatmap.get("beats") or [] if isinstance(b, dict)}
    moment_beat: dict[int, int] = {}
    for b in beatmap.get("beats") or []:
        if not isinstance(b, dict):
            continue
        for m in b.get("moments") or []:
            if isinstance(m, dict) and isinstance(m.get("order"), int):
                moment_beat[m["order"]] = b.get("order")

    def _moment(value: Any) -> int | None:
        try:
            num = int(value)
        except (TypeError, ValueError):
            return None
        return num if num in moment_beat else None

    def _order(value: Any) -> int | None:
        try:
            num = int(value)
        except (TypeError, ValueError):
            return None
        return num if num in orders else None

    threads: list[dict[str, Any]] = []
    raw_threads = beatmap.get("threads")
    for raw in raw_threads if isinstance(raw_threads, list) else []:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()[:60]
        raw_beats = raw.get("beats")
        beat_orders = sorted({o for o in (_order(v) for v in (raw_beats if isinstance(raw_beats, list) else [])) if o is not None})
        if name and beat_orders:
            thread: dict[str, Any] = {"name": name, "beats": beat_orders}
            summary = str(raw.get("summary") or "").strip()[:280]
            if summary:
                thread["summary"] = summary
            raw_notes = raw.get("notes")
            notes: dict[str, str] = {}
            for key, text in (raw_notes.items() if isinstance(raw_notes, dict) else []):
                order = _order(key)
                text = str(text or "").strip()[:140]
                if order in beat_orders and text:
                    notes[str(order)] = text
            if notes:
                thread["notes"] = notes
            threads.append(thread)
        # How many the prompt asks for is a Beat Map setting; these caps are
        # the settings' upper bounds.
        if len(threads) >= 10:
            break
    beatmap["threads"] = threads

    links: list[dict[str, Any]] = []
    raw_links = beatmap.get("links")
    for raw in raw_links if isinstance(raw_links, list) else []:
        if not isinstance(raw, dict):
            continue
        src_m, dst_m = _moment(raw.get("from_moment")), _moment(raw.get("to_moment"))
        src = _order(raw.get("from"))
        if src is None and src_m is not None:
            src = moment_beat.get(src_m)
        dst = _order(raw.get("to"))
        if dst is None and dst_m is not None:
            dst = moment_beat.get(dst_m)
        if src is None or dst is None or src == dst:
            continue
        if src > dst:
            src, dst = dst, src
            src_m, dst_m = dst_m, src_m
        link: dict[str, Any] = {"from": src, "to": dst, "label": str(raw.get("label") or "").strip()[:60]}
        reason = str(raw.get("reason") or "").strip()[:300]
        if reason:
            link["reason"] = reason
        # An echo is a line or image that returns with a new meaning; any
        # other link is a setup and its payoff, the default.
        if str(raw.get("kind") or "").strip().lower() == "echo":
            link["kind"] = "echo"
        if src_m is not None and moment_beat.get(src_m) == src:
            link["from_moment"] = src_m
        if dst_m is not None and moment_beat.get(dst_m) == dst:
            link["to_moment"] = dst_m
        links.append(link)
        if len(links) >= 30:
            break
    beatmap["links"] = links

    # Setups planted here that don't pay off in this scene. They may pay off
    # later in the book. Left out of maps made before this existed, so the
    # page can tell "none" from "not asked for".
    raw_open = beatmap.get("open_setups")
    if isinstance(raw_open, list):
        open_setups: list[dict[str, Any]] = []
        for raw in raw_open:
            if not isinstance(raw, dict):
                continue
            m = _moment(raw.get("moment"))
            beat = _order(raw.get("beat"))
            if beat is None and m is not None:
                beat = moment_beat.get(m)
            label = str(raw.get("label") or "").strip()[:60]
            if beat is None or not label:
                continue
            item: dict[str, Any] = {"beat": beat, "label": label}
            if m is not None and moment_beat.get(m) == beat:
                item["moment"] = m
            note = str(raw.get("note") or raw.get("reason") or "").strip()[:300]
            if note:
                item["note"] = note
            open_setups.append(item)
            if len(open_setups) >= 15:
                break
        beatmap["open_setups"] = open_setups
    elif "open_setups" in beatmap:
        del beatmap["open_setups"]


def heuristic_beatmap_extractor(rel_path: str, raw_scene_text: str, agent: str = "claude", guidance: str = "") -> dict[str, Any]:
    """Deterministic, robust fallback extractor for scene beats and moments.

    Segments the scene's paragraphs into logical narrative beats and extracts
    sequential dialogue/action moments with verified verbatim quotations.
    """
    _fm, body = split_frontmatter(raw_scene_text)
    prose = prose_only(extract_scene_text(body))
    paras = paragraph_blocks(prose)

    total_paras = max(1, len(paras))
    # Determine number of beats (between 3 and 6, obeying guidance if specified)
    match_beats = re.search(r'\b([2-8])\s+beats?\b', guidance.lower()) if guidance else None
    if match_beats:
        num_beats = min(8, max(2, int(match_beats.group(1))))
    else:
        num_beats = min(6, max(3, (total_paras + 2) // 3))
    paras_per_beat = max(1, total_paras // num_beats)

    # Common dramatic curve templates based on beat count
    tension_curves = {
        3: [30, 85, 45],
        4: [25, 60, 90, 40],
        5: [25, 45, 75, 95, 50],
        6: [20, 40, 65, 80, 95, 50],
    }
    curve = tension_curves.get(num_beats, [20 + int(70 * (i / max(1, num_beats - 1))) for i in range(num_beats)])

    beat_titles = [
        "The opening / Setup",
        "The shift / Rising pressure",
        "The complication / Evidence",
        "The confrontation",
        "The revelation / Turning point",
        "The aftermath / Resolution",
    ]

    beats: list[dict[str, Any]] = []
    moment_counter = 1

    dialogue_re = re.compile(r'[“"][^”"]+[”"]')

    for b_idx in range(num_beats):
        start_p = b_idx * paras_per_beat
        if b_idx == num_beats - 1:
            end_p = total_paras - 1
        else:
            end_p = min(total_paras - 1, (b_idx + 1) * paras_per_beat - 1)
        if start_p > end_p:
            start_p = end_p

        is_tp = (b_idx == max(1, num_beats - 2))
        tension = curve[b_idx] if b_idx < len(curve) else 50
        title = beat_titles[min(b_idx, len(beat_titles) - 1)]

        beat_moments: list[dict[str, Any]] = []

        for p_idx in range(start_p, end_p + 1):
            if p_idx >= len(paras):
                break
            p_text = paras[p_idx].strip()
            if not p_text:
                continue

            matches = list(dialogue_re.finditer(p_text))
            if matches:
                for match in matches:
                    quote = match.group(0).strip('“”"')
                    # Infer speaker from following or preceding tag if available
                    after_text = p_text[match.end(): match.end() + 40]
                    speaker_match = re.search(r'\b(said|asked|whispered|murmured|answered|shouted)\s+([A-Z][a-z]+)', after_text)
                    if not speaker_match:
                        speaker_match = re.search(r'([A-Z][a-z]+)\s+(said|asked|whispered|murmured|answered|shouted)', after_text)
                    speaker = speaker_match.group(2) if speaker_match else None
                    if not speaker and speaker_match:
                        speaker = speaker_match.group(1)

                    beat_moments.append({
                        "id": f"m-{moment_counter:02d}",
                        "order": moment_counter,
                        "type": "dialogue",
                        "speaker": speaker,
                        "text": f'"{quote}"',
                        "source_ref": {
                            "paragraph": p_idx,
                            "exact_quote": match.group(0),
                        },
                        "valid_anchor": True,
                    })
                    moment_counter += 1
            else:
                # Narrative action / reaction
                sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', p_text) if s.strip()]
                first_sent = sentences[0] if sentences else p_text[:80]
                m_type = "action"
                if any(w in first_sent.lower() for w in ["silence", "paused", "looked", "stared", "hesitated"]):
                    m_type = "silent_reaction"
                elif any(w in first_sent.lower() for w in ["thought", "remembered", "wished", "knew", "felt"]):
                    m_type = "interiority"

                beat_moments.append({
                    "id": f"m-{moment_counter:02d}",
                    "order": moment_counter,
                    "type": m_type,
                    "speaker": None,
                    "text": first_sent,
                    "source_ref": {
                        "paragraph": p_idx,
                        "exact_quote": first_sent,
                    },
                    "valid_anchor": True,
                })
                moment_counter += 1

        first_p_summary = paras[start_p][:90].strip() if start_p < len(paras) else ""
        summary = first_p_summary.rstrip(".,;:!?") + "..." if first_p_summary else "Scene progression."

        beats.append({
            "id": f"beat-{b_idx + 1}",
            "order": b_idx + 1,
            "title": title,
            "summary": summary,
            "start_paragraph": start_p,
            "end_paragraph": end_p,
            "estimated_tension": tension,
            "is_turning_point": is_tp,
            "moments": beat_moments,
        })

    revision_hash = compute_scene_hash(raw_scene_text)
    now_iso = datetime.now(timezone.utc).isoformat()

    return {
        "schema_version": BEATMAP_SCHEMA_VERSION,
        "map_version": f"bm_{uuid.uuid4().hex[:12]}",
        "scene_path": str(Path(rel_path)).replace("\\", "/"),
        "analyzed_revision_hash": revision_hash,
        "generated_at": now_iso,
        "agent_used": agent,
        "model_used": f"{agent}-heuristic-v1",
        "overall_scene_summary": f"Scene progression spanning {total_paras} paragraphs and {moment_counter - 1} ordered moments.",
        "beats": beats,
        "stale": False,
    }


DEFAULT_BEATMAP_PROMPT = """## What a beat is

Divide this scene into chronological narrative beats. Start a new beat only at a genuine shift in dramatic progression, conflict, or character dynamics. If Author Guidance is given, follow it.

## For each beat, provide

- **title**: a short label for the beat
- **summary**: one clear sentence on the causal progression
- **start_paragraph** and **end_paragraph**: integer paragraph indexes
- **estimated_tension**: an integer from 0 to 100 for the dramatic tension (psychological stakes, conflict, uncertainty, emotional intensity)
- **is_turning_point**: true for a pivotal shift, confrontation, or climax
- **moments**: the key dramatic moments inside this beat, in order

The beat count, moments per beat and title length are set in Beat Map settings and listed below."""

# Settings › Beat Map choices, and what each asks the agent for.
BEAT_COUNT_PRESETS: dict[str, str] = {
    "tight": "3-5",
    "balanced": "5-8",
    "detailed": "8-14",
    "micro": "12-20",
}
MOMENT_COUNT_OPTIONS: tuple[str, ...] = ("auto", "1-3", "2-4", "3-6", "4-8")
DEFAULT_MOMENTS_PER_BEAT = "3-6"
TITLE_STYLES: dict[str, str] = {
    "short": "concise, 2-4 words",
    "descriptive": "a descriptive phrase of 4-7 words",
    "sentence": "one short sentence that names what happens",
}


def _beat_count_rule(target_beats: str) -> str:
    """The beat count the agent is asked for, or "" for Auto."""
    value = str(target_beats or "").strip().lower()
    if not value or value == "auto":
        return ""
    value = BEAT_COUNT_PRESETS.get(value, value)
    if re.fullmatch(r"\d{1,3}", value):
        return f"exactly {int(value)} beats"
    m = re.fullmatch(r"(\d{1,3})\s*[-–]\s*(\d{1,3})", value)
    if m:
        lo, hi = sorted((int(m.group(1)), int(m.group(2))))
        return f"between {lo} and {hi} beats"
    return ""


def _moment_count_rule(moments_per_beat: str) -> str:
    value = str(moments_per_beat or "").strip().lower()
    if not value or value == "auto":
        value = DEFAULT_MOMENTS_PER_BEAT
    m = re.fullmatch(r"(\d{1,2})\s*[-–]\s*(\d{1,2})", value)
    if m:
        lo, hi = sorted((int(m.group(1)), int(m.group(2))))
        return f"{lo} to {hi} moments in each beat"
    if re.fullmatch(r"\d{1,2}", value):
        return f"exactly {int(value)} moments in each beat"
    return "3 to 6 moments in each beat"

DEFAULT_BEATMAP_TENSION_RUBRIC = """- 0-25: Low / Calm exposition, domestic routine, low external or internal conflict.
- 26-50: Moderate / Simmering friction, subtle unease, curiosity, subtext.
- 51-75: High / Active confrontation, escalation, heightened stakes, urgency.
- 76-100: Peak / Climax, major revelation, acute crisis, life-altering turning point."""


def _limit_rule(n: int) -> str:
    return "none; send an empty list" if n <= 0 else f"at most {n}, the strongest first"


def build_beatmap_prompt(
    scene_text: str,
    rel_path: str,
    guidance: str = "",
    custom_prompt: str = "",
    custom_rubric: str = "",
    target_beats: str = "",
    moments_per_beat: str = "",
    title_style: str = "",
    max_links: int = 8,
    max_open_setups: int = 5,
    max_threads: int = 4,
) -> str:
    """Build the prompt instructing the AI agent to produce a structured beat map."""
    _fm, body = split_frontmatter(scene_text)
    prose = prose_only(extract_scene_text(body))
    paras = paragraph_blocks(prose)

    numbered_paras = "\n\n".join(f"[Paragraph {i}]: {p}" for i, p in enumerate(paras))
    guidance_section = (
        f"\nSpecial Author Guidance:\n{guidance.strip()}\n"
        "Please prioritize and adhere strictly to this author guidance when structuring the beats and tension curve.\n"
        if guidance
        else ""
    )

    pacing_note = ""
    beat_rule = _beat_count_rule(target_beats)
    if beat_rule:
        pacing_note = f"\n   - Target Beat Count: Divide this scene into {beat_rule}."
    title_rule = TITLE_STYLES.get(str(title_style or "").strip().lower(), TITLE_STYLES["short"])
    settings_note = (
        "\n\n   Settings (these take priority over any counts above):\n"
        f"   - Beats: {beat_rule or 'as many as the scene genuinely has'}\n"
        f"   - Moments: {_moment_count_rule(moments_per_beat)}\n"
        f"   - Beat titles: {title_rule}\n"
        f"   - Threads: {_limit_rule(max_threads)}\n"
        f"   - Links (setups and echoes together): {_limit_rule(max_links)}\n"
        f"   - Left open (open_setups): {_limit_rule(max_open_setups)}"
    )

    structure_instructions = custom_prompt.strip() if custom_prompt.strip() else DEFAULT_BEATMAP_PROMPT
    scoring_rubric = custom_rubric.strip() if custom_rubric.strip() else DEFAULT_BEATMAP_TENSION_RUBRIC

    return f"""You are analyzing a manuscript scene for Proseview's Visual Beat Map.
Scene Path: {rel_path}
Total Paragraphs: {len(paras)} (indexed 0 to {len(paras) - 1})
{guidance_section}
Instructions:
1. COMPLETE SCENE COVERAGE (CRITICAL):
   - Your narrative beats MUST span the ENTIRE scene continuously from start to finish without gaps or early cutoff.
   - Beat 1 must begin at paragraph 0 (start_paragraph: 0).
   - The final beat MUST end at paragraph {len(paras) - 1} (end_paragraph: {len(paras) - 1}).
   - You MUST analyze and map the entire scene all the way through to the final closing lines ([Paragraph {len(paras) - 1}]). Do NOT stop or truncate before the end of the manuscript text.{pacing_note}
2. Structure & Pacing:
{structure_instructions}{settings_note}

   Scoring Rubric for estimated_tension (0 to 100):
{scoring_rubric}
3. For each moment:
   - order: sequential 1-based integer numbered continuously across the entire scene (1, 2, 3...)
   - type: one of "dialogue", "action", "silent_reaction", "interiority"
   - speaker: character name if dialogue or attributed reaction, else null
   - text: concise description of the moment
   - source_ref: {{"paragraph": <int>, "exact_quote": "<EXACT VERBATIM SUBSTRING FROM MANUSCRIPT>"}}
   CRITICAL: "exact_quote" MUST be an exact character-for-character substring of that paragraph in the manuscript so Proseview can highlight and anchor to it. Do NOT paraphrase or invent quotes.
4. Threads and setups (optional, include only what the scene really has):
   - threads: storylines that run in the background through several beats, apart from the main action (an errand in progress, another character's agenda). Each: {{"name": "<2-4 words>", "summary": "<one sentence: what this storyline is and why it matters to the scene>", "beats": [<beat orders it touches>], "notes": {{"<beat order>": "<a short phrase on what happens to this thread in that beat>"}}}}, with a note for every beat it touches. How many: see Settings below.
   - links: a moment in one beat tied to a later one. Two kinds:
     - "setup": something planted that a later moment pays off, answers or breaks (a promise, an object that returns, a plan).
     - "echo": a line, image or gesture that comes back later with a new meaning (a repeated phrase, a mirrored action). Keep deliberate echoes even when nothing in the plot depends on them.
     Each: {{"kind": "setup" or "echo", "from": <earlier beat order>, "from_moment": <order of the earlier moment>, "to": <later beat order>, "to_moment": <order of the later moment>, "label": "<1-3 words>", "reason": "<one plain sentence: what the first moment plants and how the later one answers, reverses or echoes it>"}}. Both ends must be moments you listed; add a moment for either if needed. Leave out loose resemblances you cannot explain in one sentence. How many: see Settings below.
   - open_setups: things planted in this scene that nothing later in the scene pays off (they may pay off in another scene). Each: {{"beat": <beat order>, "moment": <moment order>, "label": "<1-3 words>", "note": "<one plain sentence on what is left open>"}}. How many: see Settings below.
   Use empty lists when the scene has none.
   IMPORTANT: Ensure the output is strictly valid JSON. Any double quotes inside string fields (like dialogue quotes in "exact_quote" or "text") MUST be properly escaped with a backslash (\"). Do NOT include trailing commas.

Numbered Scene Paragraphs:
{numbered_paras}

Output valid JSON matching this schema:
{{
  "overall_scene_summary": "1-2 sentence overview of the entire scene from opening to final lines",
  "beats": [
    {{
      "order": 1,
      "title": "Beat Title",
      "summary": "Beat summary sentence.",
      "start_paragraph": 0,
      "end_paragraph": 2,
      "estimated_tension": 25,
      "is_turning_point": false,
      "moments": [
        {{
          "order": 1,
          "type": "dialogue",
          "speaker": "Alice",
          "text": "Alice asks if the tea is ready.",
          "source_ref": {{
            "paragraph": 0,
            "exact_quote": "Is the tea ready?"
          }}
        }}
      ]
    }}
  ],
  "threads": [{{"name": "Miller's committee", "summary": "Nima's hunt for a committee member runs under every favor he does.", "beats": [1, 6], "notes": {{"1": "Miller names the missing seat", "6": "He finally asks"}}}}],
  "links": [{{"kind": "setup", "from": 2, "from_moment": 4, "to": 5, "to_moment": 12, "label": "promise broken", "reason": "She promises to call before the party and is silent when it comes."}}],
  "open_setups": [{{"beat": 3, "moment": 8, "label": "the spare key", "note": "He pockets her spare key and the scene never says what for."}}]
}}
"""


def build_beatmap_chat_context(repo_root: Path, rel_path: str, raw_scene_text: str) -> str:
    """What the Beat map chat skill sends with its turn.

    The same instructions, rubric and numbered paragraphs the Update button
    sends (including the writer's custom prompt from Beat Map settings), with
    the answer wrapped in a card the writer applies instead of bare JSON.
    """
    cfg = Config.load(repo_root)
    prompt = build_beatmap_prompt(
        raw_scene_text,
        rel_path,
        custom_prompt=cfg.beatmap.prompt,
        custom_rubric=cfg.beatmap.tension_rubric,
        target_beats=cfg.beatmap.target_beats,
        moments_per_beat=cfg.beatmap.moments_per_beat,
        title_style=cfg.beatmap.title_style,
        max_links=cfg.beatmap.max_links,
        max_open_setups=cfg.beatmap.max_open_setups,
        max_threads=cfg.beatmap.max_threads,
    )
    return (
        "BEGIN BEAT MAP SKILL CONTEXT\n"
        + prompt
        + "\n\nIn this chat, do not answer with bare JSON. Put a complete map inside one "
        "```proseview:beatmap-patch block as {\"replace\": true, ...the fields above...}; "
        "for a change to an existing map, send only what changes, as the Beat map skill describes.\n"
        "END BEAT MAP SKILL CONTEXT"
    )


def parse_agent_json(raw_text: str, agent: str = "agent") -> dict[str, Any]:
    """Robustly parse JSON returned by an LLM agent, repairing common syntax glitches.

    Handles:
    - Markdown code fences (```json ... ```)
    - Chat preamble or concluding remarks
    - Unescaped internal double quotes inside strings (common in dialogue excerpts)
    - Trailing commas in arrays or objects
    - Unescaped newlines in string literals
    - Root wrappers (e.g. {"beatmap": {"beats": ...}})
    """
    if not raw_text or not raw_text.strip():
        raise ValueError(f"Agent '{agent}' returned empty response.")

    text = raw_text.strip()

    # 1. First, try markdown code block extraction if present
    code_blocks = re.findall(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    candidates: list[str] = []
    if code_blocks:
        for cb in code_blocks:
            cb_str = cb.strip()
            if "{" in cb_str or "[" in cb_str:
                candidates.append(cb_str)

    # 2. Add unclosed markdown blocks, greedy brace/bracket extraction, and text starting from first delimiter
    unclosed = re.search(r"```(?:json)?\s*([{\[][\s\S]*)", text, re.IGNORECASE)
    if unclosed:
        candidates.append(unclosed.group(1).strip())

    m_brace = re.search(r"\{[\s\S]*\}", text)
    if m_brace:
        candidates.append(m_brace.group(0))

    m_bracket = re.search(r"\[[\s\S]*\]", text)
    if m_bracket:
        candidates.append(m_bracket.group(0))

    first_brace = text.find("{")
    if first_brace != -1:
        candidates.append(text[first_brace:])

    first_bracket = text.find("[")
    if first_bracket != -1:
        candidates.append(text[first_bracket:])

    candidates.append(text)

    def _extract_beats_dict(obj: Any) -> dict[str, Any] | None:
        if isinstance(obj, dict):
            if "beats" in obj and isinstance(obj["beats"], list):
                return obj
            for key in ("beatmap", "scene_beatmap", "beat_map", "scene_beat_map", "data", "narrative_beats", "story_beats", "result"):
                nested = obj.get(key)
                if isinstance(nested, dict) and "beats" in nested and isinstance(nested["beats"], list):
                    return nested
                if isinstance(nested, list) and nested and isinstance(nested[0], dict):
                    return {"beats": nested}
            # Also check if any key in the dict holds a list of beat-like objects
            for key, val in obj.items():
                if isinstance(val, list) and val and isinstance(val[0], dict) and ("title" in val[0] or "order" in val[0] or "summary" in val[0]):
                    return {**obj, "beats": val}
        elif isinstance(obj, list) and obj and isinstance(obj[0], dict) and ("title" in obj[0] or "order" in obj[0] or "summary" in obj[0]):
            return {"beats": obj}
        return None

    # 3. Fast path: Standard json.loads
    for cand in candidates:
        try:
            parsed = json.loads(cand, strict=False)
            res = _extract_beats_dict(parsed)
            if res is not None:
                return res
        except Exception:
            pass

    # 4. Try json_repair library (specialized in fixing LLM JSON syntax errors)
    try:
        import json_repair

        for cand in candidates:
            try:
                parsed = json_repair.loads(cand)
                res = _extract_beats_dict(parsed)
                if res is not None:
                    return res
            except Exception:
                pass
        try:
            parsed = json_repair.loads(text)
            res = _extract_beats_dict(parsed)
            if res is not None:
                return res
        except Exception:
            pass
    except ImportError:
        pass

    # 5. Native regex repair fallback (handles trailing commas, unescaped quotes, etc.)
    for cand in candidates:
        try:
            # Strip trailing commas before closing braces/brackets
            repaired = re.sub(r",\s*([}\]])", r"\1", cand)
            brace_m = re.search(r"\{[\s\S]*\}", repaired)
            if brace_m:
                repaired = brace_m.group(0)
            parsed = json.loads(repaired, strict=False)
            res = _extract_beats_dict(parsed)
            if res is not None:
                return res
        except Exception:
            pass

    # If all parsing attempts failed, raise a descriptive error
    preview = (text[:120] + "...") if len(text) > 120 else text
    raise ValueError(f"Agent '{agent}' output did not contain a valid beat map JSON object. (Received: {preview!r})")


def extract_beatmap_with_agent(
    repo_root: Path,
    rel_path: str,
    raw_scene_text: str,
    agent: str = "claude",
    model: str = "",
    guidance: str = "",
    discuss_manager: Any = None,
) -> dict[str, Any]:
    """Extract a beat map using the configured agent CLI via DiscussManager, or fallback."""
    if discuss_manager is not None and hasattr(discuss_manager, "_client_for"):
        client = discuss_manager._client_for(agent)
        if not client:
            raise RuntimeError(f"Agent '{agent}' client could not be started.")

        cfg = Config.load(repo_root) if repo_root else Config()
        prompt = build_beatmap_prompt(
            raw_scene_text,
            rel_path,
            guidance=guidance,
            custom_prompt=cfg.beatmap.prompt,
            custom_rubric=cfg.beatmap.tension_rubric,
            target_beats=cfg.beatmap.target_beats,
        moments_per_beat=cfg.beatmap.moments_per_beat,
        title_style=cfg.beatmap.title_style,
        max_links=cfg.beatmap.max_links,
        max_open_setups=cfg.beatmap.max_open_setups,
        max_threads=cfg.beatmap.max_threads,
        )
        # Ephemeral turn call
        thread_params: dict[str, Any] = {
            "cwd": str(repo_root),
            "approvalPolicy": "never",
            "ephemeral": True,
        }
        if agent == "codex":
            if not cfg.beatmap.instructions:
                thread_params["config"] = {"project_doc_max_bytes": 0}
        elif agent == "claude":
            thread_params["settingSources"] = ["user", "project", "local"] if cfg.beatmap.instructions else ["user"]

        started = client.request("thread/start", thread_params)
        thread = started.get("thread") if isinstance(started.get("thread"), dict) else {}
        thread_id = str(thread.get("id") or "")
        if not thread_id:
            raise RuntimeError(f"Failed to start thread for agent '{agent}'.")

        turn_params: dict[str, Any] = {
            "threadId": thread_id,
            "input": [{"type": "text", "text": prompt}],
            "cwd": str(repo_root),
            "approvalPolicy": "never",
            "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
            "mayWrite": False,
        }
        chosen_model = model or cfg.beatmap.model
        if chosen_model:
            turn_params["model"] = chosen_model

        # Check if client can execute one-off turn
        one_off = getattr(discuss_manager, "_one_offs", None)
        if not isinstance(one_off, dict):
            raise RuntimeError("Discuss manager does not support one-off turns.")

        key = discuss_manager._thread_key(agent, thread_id)
        from .discuss import _OneOff
        holder = _OneOff()
        discuss_manager._one_offs[key] = holder
        _fm, body = split_frontmatter(raw_scene_text)
        prose = prose_only(extract_scene_text(body))
        clean_rel = str(Path(rel_path)).replace("\\", "/")
        job_key = f"{repo_root.resolve()}:{clean_rel}"
        with _active_beatmap_lock:
            _active_beatmap_jobs[job_key] = {
                "scene_path": clean_rel,
                "agent": agent,
                "started_at": time.time(),
                "holder": holder,
                "word_count": len(prose.split()),
                "total_paragraphs": len(paragraph_blocks(prose)),
            }
        try:
            client.request("turn/start", turn_params)
            if not holder.done.wait(timeout=BEATMAP_AGENT_TIMEOUT):
                raise TimeoutError(f"Agent '{agent}' timed out after {BEATMAP_AGENT_TIMEOUT:.0f} seconds.")
            raw_output = (holder.text or holder.draft or "").strip()
            if not raw_output:
                raise RuntimeError(f"Agent '{agent}' returned empty response.")
            # Robustly parse and repair agent JSON output, falling back to heuristic with guidance if malformed
            try:
                parsed = parse_agent_json(raw_output, agent=agent)
            except Exception:
                parsed = heuristic_beatmap_extractor(rel_path, raw_scene_text, agent=agent, guidance=guidance)
                parsed["model_used"] = f"{agent}-heuristic-fallback"
            parsed["schema_version"] = BEATMAP_SCHEMA_VERSION
            if not parsed.get("map_version"):
                parsed["map_version"] = f"bm_{uuid.uuid4().hex[:12]}"
            parsed["scene_path"] = str(Path(rel_path)).replace("\\", "/")
            parsed["analyzed_revision_hash"] = compute_scene_hash(raw_scene_text)
            parsed["generated_at"] = datetime.now(timezone.utc).isoformat()
            parsed["agent_used"] = agent
            if not parsed.get("model_used"):
                parsed["model_used"] = model or f"{agent}-cli"
            # Add IDs if missing
            for b_idx, b in enumerate(parsed.get("beats", [])):
                b["id"] = b.get("id") or f"beat-{b_idx + 1}"
                b["order"] = b.get("order") or (b_idx + 1)
                for m_idx, mo in enumerate(b.get("moments", [])):
                    mo["id"] = mo.get("id") or f"m-{mo.get('order', m_idx + 1):02d}"
            return parsed
        finally:
            with _active_beatmap_lock:
                _active_beatmap_jobs.pop(job_key, None)
            discuss_manager._one_offs.pop(key, None)
            discard = getattr(client, "discard_ephemeral_thread", None)
            if callable(discard):
                try:
                    discard(thread_id)
                except Exception:
                    pass

    return heuristic_beatmap_extractor(rel_path, raw_scene_text, agent=agent, guidance=guidance)


def get_scene_beatmap(repo_root: Path, rel_path: str) -> dict[str, Any]:
    """Retrieve the beatmap for a scene, returning whether it exists and is stale."""
    cfg = Config.load(repo_root)
    manuscript_dir = resolve_manuscript_dir(repo_root, cfg.manuscript_subdir)
    scene_path = (manuscript_dir / rel_path).resolve()

    if not scene_path.is_relative_to(manuscript_dir.resolve()) or not scene_path.is_file():
        raise FileNotFoundError(f"Scene not found: {rel_path}")

    raw_text = read_repo_text(scene_path)
    cached = load_cached_beatmap(repo_root, rel_path)

    if not cached:
        return {
            "ok": True,
            "has_map": False,
            "stale": False,
            "scene_path": str(Path(rel_path)).replace("\\", "/"),
            "current_revision_hash": compute_scene_hash(raw_text),
        }

    validated = validate_beatmap_anchors(cached, raw_text)
    return {
        "ok": True,
        "has_map": True,
        "stale": validated.get("stale", False),
        "beatmap": validated,
        "current_revision_hash": compute_scene_hash(raw_text),
    }


def generate_scene_beatmap(
    repo_root: Path,
    rel_path: str,
    agent: str = "",
    model: str = "",
    guidance: str = "",
    discuss_manager: Any = None,
) -> dict[str, Any]:
    """Generate or update the beatmap for a scene on demand and persist it."""
    cfg = Config.load(repo_root)
    agent = agent or cfg.beatmap.agent or "claude"
    model = model or cfg.beatmap.model or ""
    manuscript_dir = resolve_manuscript_dir(repo_root, cfg.manuscript_subdir)
    scene_path = (manuscript_dir / rel_path).resolve()

    if not scene_path.is_relative_to(manuscript_dir.resolve()) or not scene_path.is_file():
        raise FileNotFoundError(f"Scene not found: {rel_path}")

    raw_text = read_repo_text(scene_path)
    beatmap = extract_beatmap_with_agent(
        repo_root=repo_root,
        rel_path=rel_path,
        raw_scene_text=raw_text,
        agent=agent,
        model=model,
        guidance=guidance,
        discuss_manager=discuss_manager,
    )

    # Re-read manuscript text AFTER agent extraction to catch any edits made during generation
    current_text = read_repo_text(scene_path)
    beatmap["map_version"] = f"bm_{uuid.uuid4().hex[:12]}"
    validated = validate_beatmap_anchors(beatmap, current_text)
    save_cached_beatmap(repo_root, rel_path, validated)

    return {
        "ok": True,
        "has_map": True,
        "stale": validated.get("stale", False),
        "beatmap": validated,
    }


def patch_scene_beatmap(
    repo_root: Path,
    rel_path: str,
    patch_payload: dict[str, Any],
) -> dict[str, Any]:
    """Patch one or more beats in an existing cached beatmap or create one if absent.

    Supports modifying:
    - estimated_tension (0-100)
    - title (string)
    - summary (string)
    - is_turning_point (bool)
    """
    cfg = Config.load(repo_root)
    manuscript_dir = resolve_manuscript_dir(repo_root, cfg.manuscript_subdir)
    scene_path = (manuscript_dir / rel_path).resolve()

    if not scene_path.is_relative_to(manuscript_dir.resolve()) or not scene_path.is_file():
        raise FileNotFoundError(f"Scene not found: {rel_path}")

    raw_text = read_repo_text(scene_path)
    beatmap = load_cached_beatmap(repo_root, rel_path)
    is_full_map = (
        patch_payload.get("replace") is True
        and isinstance(patch_payload.get("beats"), list)
        and bool(patch_payload["beats"])
    )
    if not beatmap and is_full_map:
        # A complete map written in chat needs no separate agent run.
        beatmap = {
            "schema_version": BEATMAP_SCHEMA_VERSION,
            "scene_path": str(Path(rel_path)).replace("\\", "/"),
            "agent_used": "chat",
            "model_used": "chat",
        }
    elif not beatmap:
        gen = generate_scene_beatmap(repo_root, rel_path)
        beatmap = gen["beatmap"]

    # A whole new map replaces the old one, so the old map's version doesn't
    # matter; what matters is that the scene still reads as it did when the
    # map was written.
    if is_full_map:
        expected_scene = str(patch_payload.get("expected_scene_revision") or "")
        if expected_scene:
            exp_clean = expected_scene.removeprefix("sha256:")
            act_clean = compute_scene_hash(raw_text).removeprefix("sha256:")
            if exp_clean != act_clean:
                raise ValueError(
                    "Beatmap revision conflict: the scene was edited after this map was written "
                    f"(written for {exp_clean[:8]}, scene is now {act_clean[:8]}). Ask for a new map."
                )

    # Check map version conflict if expected_map_version or target_map_version was bound to the proposal
    expected_map_ver = None if is_full_map else (
        patch_payload.get("expected_map_version")
        or patch_payload.get("target_map_version")
        or patch_payload.get("map_version")
    )
    if expected_map_ver and beatmap.get("map_version"):
        if beatmap["map_version"] != expected_map_ver:
            raise ValueError(
                f"Beatmap version conflict: proposal was created for map version {expected_map_ver}, "
                f"but active map version is {beatmap['map_version']}. The beat map has been recreated or modified."
            )

    # Check revision conflict if expected_revision or target_revision was bound to the proposal
    expected_rev = None if is_full_map else (
        patch_payload.get("expected_revision")
        or patch_payload.get("target_revision")
        or patch_payload.get("revision")
    )
    if expected_rev and beatmap.get("analyzed_revision_hash"):
        exp_clean = expected_rev.removeprefix("sha256:")
        act_clean = beatmap["analyzed_revision_hash"].removeprefix("sha256:")
        if exp_clean != act_clean:
            raise ValueError(
                f"Beatmap revision conflict: proposal was created for revision {exp_clean[:8]}, "
                f"but active map revision is {act_clean[:8]}."
            )

    # Support full structural replacement if supplied directly by chat agent
    if patch_payload.get("replace") is True and "beats" in patch_payload and isinstance(patch_payload["beats"], list):
        new_beats = patch_payload["beats"]
        # Agent JSON can be malformed; refuse it plainly rather than fail
        # halfway through the map.
        for b_idx, b in enumerate(new_beats):
            if not isinstance(b, dict):
                raise ValueError(f"Beat {b_idx + 1} in the proposed map is not an object.")
            moments = b.get("moments", [])
            if moments is None:
                b["moments"] = moments = []
            if not isinstance(moments, list) or not all(isinstance(mo, dict) for mo in moments):
                raise ValueError(f"Beat {b_idx + 1} in the proposed map has malformed moments.")
        moment_count = 0
        for b_idx, b in enumerate(new_beats):
            b["order"] = b_idx + 1
            b["id"] = b.get("id") or f"beat-{b_idx + 1}"
            if "estimated_tension" in b:
                try:
                    b["estimated_tension"] = max(0, min(100, int(round(float(b["estimated_tension"])))))
                except (ValueError, TypeError):
                    b["estimated_tension"] = 50
            b["is_turning_point"] = bool(b.get("is_turning_point", False))
            for mo in b["moments"]:
                moment_count += 1
                try:
                    mo["order"] = int(mo.get("order"))
                except (TypeError, ValueError):
                    mo["order"] = moment_count
                mo["id"] = mo.get("id") or f"m-{mo['order']:02d}"
        beatmap["beats"] = new_beats
        if "overall_scene_summary" in patch_payload and patch_payload["overall_scene_summary"]:
            beatmap["overall_scene_summary"] = str(patch_payload["overall_scene_summary"])[:2000]
        # A full map is written against the scene as it is now.
        beatmap["analyzed_revision_hash"] = compute_scene_hash(raw_text)
        _apply_thread_and_link_lists(beatmap, patch_payload, replace=True)
        beatmap["generated_at"] = datetime.now(timezone.utc).isoformat()
        beatmap["map_version"] = f"bm_{uuid.uuid4().hex[:12]}"
        validated = validate_beatmap_anchors(beatmap, raw_text)
        save_cached_beatmap(repo_root, rel_path, validated)
        return {
            "ok": True,
            "has_map": True,
            "stale": validated.get("stale", False),
            "replaced": True,
            "beatmap": validated,
        }

    beats = beatmap.get("beats", [])
    if not beats:
        raise ValueError("Beatmap contains no beats to patch.")

    # Normalize patches list
    patch_list: list[dict[str, Any]] = []
    if "beats" in patch_payload and isinstance(patch_payload["beats"], list):
        patch_list = patch_payload["beats"]
    else:
        order = patch_payload.get("beat_order", patch_payload.get("order"))
        if order is not None:
            fields = dict(patch_payload.get("patch", patch_payload))
            fields["order"] = order
            patch_list.append(fields)

    lists_only = not patch_list and _apply_thread_and_link_lists(beatmap, patch_payload)
    if not patch_list and not lists_only:
        raise ValueError("No beat patches provided in payload.")

    beats_by_order = {b.get("order"): b for b in beats}
    updated_orders: list[int] = []

    for item in patch_list:
        if not isinstance(item, dict):
            continue
        order = item.get("order", item.get("beat_order"))
        try:
            order_int = int(order)
        except (TypeError, ValueError):
            continue

        target_beat = beats_by_order.get(order_int)
        if not target_beat:
            # Create and append new beat if it does not yet exist
            target_beat = {
                "id": str(item.get("id") or f"beat-{order_int}"),
                "order": order_int,
                "title": str(item.get("title") or f"Beat {order_int}").strip()[:120],
                "summary": str(item.get("summary") or "").strip()[:1000],
                "start_paragraph": int(item.get("start_paragraph", 0)) if "start_paragraph" in item else 0,
                "end_paragraph": int(item.get("end_paragraph", 0)) if "end_paragraph" in item else 0,
                "estimated_tension": max(0, min(100, int(round(float(item.get("estimated_tension", 50)))))),
                "is_turning_point": bool(item.get("is_turning_point", False)),
                "moments": list(item.get("moments") or []),
            }
            beats.append(target_beat)
            beats_by_order[order_int] = target_beat

        # Tension update (clamped 0 to 100)
        if "estimated_tension" in item:
            try:
                t_val = int(round(float(item["estimated_tension"])))
                target_beat["estimated_tension"] = max(0, min(100, t_val))
            except (ValueError, TypeError):
                pass

        # Title update
        if "title" in item and isinstance(item["title"], str):
            clean_title = item["title"].strip()
            if clean_title:
                target_beat["title"] = clean_title[:120]

        # Summary update
        if "summary" in item and isinstance(item["summary"], str):
            clean_summary = item["summary"].strip()
            if clean_summary:
                target_beat["summary"] = clean_summary[:1000]

        # Paragraph range updates
        if "start_paragraph" in item:
            try:
                target_beat["start_paragraph"] = int(item["start_paragraph"])
            except (ValueError, TypeError):
                pass
        if "end_paragraph" in item:
            try:
                target_beat["end_paragraph"] = int(item["end_paragraph"])
            except (ValueError, TypeError):
                pass

        # Moments list update
        if "moments" in item and isinstance(item["moments"], list):
            target_beat["moments"] = item["moments"]

        # Turning point update
        if "is_turning_point" in item:
            target_beat["is_turning_point"] = bool(item["is_turning_point"])

        updated_orders.append(order_int)

    if patch_list:
        _apply_thread_and_link_lists(beatmap, patch_payload)
    if not updated_orders and not lists_only:
        raise ValueError("No matching beats found to patch.")

    def _safe_sort_key(b: Any) -> int:
        try:
            return int(b.get("order", 0))
        except (ValueError, TypeError, AttributeError):
            return 0

    beats.sort(key=_safe_sort_key)
    beatmap["beats"] = beats
    beatmap["generated_at"] = datetime.now(timezone.utc).isoformat()
    beatmap["map_version"] = f"bm_{uuid.uuid4().hex[:12]}"
    validated = validate_beatmap_anchors(beatmap, raw_text)
    save_cached_beatmap(repo_root, rel_path, validated)

    return {
        "ok": True,
        "has_map": True,
        "stale": validated.get("stale", False),
        "patched_beats": updated_orders,
        "beatmap": validated,
    }


def _apply_thread_and_link_lists(beatmap: dict[str, Any], payload: dict[str, Any], replace: bool = False) -> bool:
    """Take the payload's complete threads and links lists, when it sends them.

    A full map (replace) without them has none. Returns whether either list
    was given. The lists are cleaned against the beats when the map is validated.
    """
    given = False
    for key in ("threads", "links"):
        if isinstance(payload.get(key), list):
            beatmap[key] = payload[key]
            given = True
        elif replace:
            beatmap[key] = []
    if isinstance(payload.get("open_setups"), list):
        beatmap["open_setups"] = payload["open_setups"]
        given = True
    elif replace:
        beatmap.pop("open_setups", None)
    return given


def format_beatmap_for_context(beatmap: dict[str, Any]) -> str:
    """Format a beatmap into a clean, structured textual representation for LLM context."""
    if not beatmap or not beatmap.get("beats"):
        return ""

    lines = [
        "BEGIN SCENE BEAT MAP",
        f"Scene Path: {beatmap.get('scene_path', 'unknown')}",
        f"Map Version: {beatmap.get('map_version', 'initial')}",
        f"Status: {'OUTDATED (Manuscript edited since map was created)' if beatmap.get('stale') else 'UP-TO-DATE'}",
        f"Overall Summary: {beatmap.get('overall_scene_summary', '')}",
        "Beats and Narrative Trajectory:",
    ]
    for b in beatmap.get("beats", []):
        order = b.get("order", 1)
        title = b.get("title", "")
        tension = b.get("estimated_tension", 50)
        tp_flag = " [TURNING POINT]" if b.get("is_turning_point") else ""
        p_start = b.get("start_paragraph", 0)
        p_end = b.get("end_paragraph", 0)
        lines.append(
            f"- Beat {order}: \"{title}\"{tp_flag} | Dramatic Tension: {tension}/100 | Paragraphs: {p_start}–{p_end}"
        )
        if b.get("summary"):
            lines.append(f"  Summary: {b.get('summary')}")
        moments = b.get("moments", [])
        if moments:
            lines.append(f"  Moments ({len(moments)} total):")
            for m in moments[:25]:
                speaker_prefix = f"{m.get('speaker')}: " if m.get("speaker") else ""
                txt = (m.get("text") or "").replace("\n", " ").strip()
                if len(txt) > 85:
                    txt = txt[:82] + "..."
                p_idx = m.get("source_ref", {}).get("paragraph", "?")
                unverified = ""
                if m.get("valid_anchor") is False or (m.get("source_ref") and m["source_ref"].get("valid_anchor") is False):
                    unverified = " [UNVERIFIED: Anchor quote missing/changed in manuscript]"
                lines.append(
                    f"    - #{m.get('order', 0):02d} [{m.get('type', 'moment')}]{unverified} {speaker_prefix}\"{txt}\" (p.{p_idx})"
                )
            if len(moments) > 25:
                lines.append(f"    ... [{len(moments) - 25} more moments in Beat {order}]")

    threads = [t for t in (beatmap.get("threads") or []) if isinstance(t, dict)]
    if threads:
        lines.append("Threads (background storylines and the beats they touch):")
        for t in threads:
            beats_list = ", ".join(str(o) for o in (t.get("beats") or []))
            lines.append(f"- {t.get('name', '')}: beats {beats_list}" + (f". {t['summary']}" if t.get("summary") else ""))
            for order, note in (t.get("notes") or {}).items():
                lines.append(f"  - Beat {order}: {note}")
    links = [lk for lk in (beatmap.get("links") or []) if isinstance(lk, dict)]
    if links:
        lines.append("Setups and payoffs:")
        for lk in links:
            src = f"Beat {lk.get('from')}" + (f" (moment {lk['from_moment']})" if lk.get("from_moment") else "")
            dst = f"Beat {lk.get('to')}" + (f" (moment {lk['to_moment']})" if lk.get("to_moment") else "")
            kind = "Echo: " if lk.get("kind") == "echo" else ""
            lines.append(f"- {kind}{src} -> {dst}: {lk.get('label', '')}" + (f" ({lk['reason']})" if lk.get("reason") else ""))
    open_setups = [o for o in (beatmap.get("open_setups") or []) if isinstance(o, dict)]
    if open_setups:
        lines.append("Left open in this scene (may pay off elsewhere):")
        for o in open_setups:
            where = f"Beat {o.get('beat')}" + (f" (moment {o['moment']})" if o.get("moment") is not None else "")
            lines.append(f"- {where}: {o.get('label', '')}" + (f" ({o['note']})" if o.get("note") else ""))

    lines.append("END SCENE BEAT MAP")
    lines.append(
        "\nBeat Map Modification Guidance for Agent:\n"
        "- If the user asks you to adjust or update a beat (e.g. change tension score, title, summary, or turning point), "
        "explain your choices and provide a ```proseview:beatmap-patch block with the changes, for example:\n"
        "```proseview:beatmap-patch\n"
        "{\n"
        "  \"beat_order\": 3,\n"
        "  \"patch\": {\n"
        "    \"estimated_tension\": 85,\n"
        "    \"title\": \"The Confrontation\"\n"
        "  }\n"
        "}\n"
        "```\n"
        "- To change threads or setups and payoffs, send the complete new list in the same block: "
        "{\"threads\": [{\"name\": \"...\", \"beats\": [2, 5]}]} or {\"links\": [{\"from\": 2, \"to\": 9, \"label\": \"...\"}]}.\n"
        "- If the user asks you to restructure or recreate the beat map (e.g. changing beat count, focus on a character), "
        "explain your choices and provide a ```proseview:beatmap-recreate block with guidance, for example:\n"
        "```proseview:beatmap-recreate\n"
        "{\n"
        "  \"guidance\": \"Restructure into 4 beats with a strong focus on Babak's hesitation.\"\n"
        "}\n"
        "```\n"
        "Proseview will automatically render interactive 1-click action cards allowing the user to apply your update."
    )
    return "\n".join(lines)
