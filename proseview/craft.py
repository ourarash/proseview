"""The book principles shared by craft guides and review instructions."""

from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def craft_guides() -> list[dict]:
    return json.loads((Path(__file__).parent / "skills" / "craft_guides.json").read_text(encoding="utf-8"))


def craft_guide(action_id: str) -> dict | None:
    return next((guide for guide in craft_guides() if guide["id"] == action_id), None)


def lane_name(lane: dict) -> str:
    return lane["tab"].split(". ", 1)[-1]


def craft_focus(action_id: str, value: str) -> dict | None:
    guide = craft_guide(action_id)
    return next((lane for lane in (guide or {}).get("lanes", [])
                 if value in (lane["id"], lane["title"], lane_name(lane))), None)


#: How many revision priorities a review may give, unless the writer changes
#: it in Customize. Every review card shares it; Bird by Bird keeps its single
#: assignment. A whole chapter can need more than a scene, hence the high limit.
DEFAULT_MAX_FINDINGS = 5
MAX_FINDINGS_LIMIT = 20


# What works goes in its own short list, so the writer can tell it apart from
# the changes. The writer turns it on in Customize.
KEEP_RULE = """When the prose supports it, add a **Keep** heading with one or two bullets, each
naming an effective moment to preserve: the exact quote, its source-line link,
and a one-sentence reason. Keep items are not revision priorities. Omit the heading when
nothing clearly earns it."""


def selected_lanes_instruction(selected_lanes: list[dict], *, total_lanes: int, open_critique: bool = False) -> str:
    """How strictly the review sticks to the chosen lanes."""
    names = "; ".join(lane_name(lane) for lane in selected_lanes)
    if not open_critique:
        return f"Selected lanes: {names}. Stay within the selected lanes."
    if len(selected_lanes) < total_lanes:
        noun = "lane" if len(selected_lanes) == 1 else "lanes"
        return f"Focus on the selected {noun}: {names}."
    return (f"Selected lanes: {names}. "
            "Draw freely on the whole editorial lens.")


# Reviews got short and minor when this contract was 1,400 words of rules, most
# of them about what not to report. It now keeps only what the app depends on
# (the quote/link order, the Lane line, the rewrite lead-in) and one line for
# each failure a real review showed. Add a rule back only when a test of real
# reviews shows it is missing. See plans/review-prompt-rewrite.md.
@lru_cache(maxsize=1)
def diagram_rule() -> str:
    """Shared Flat vs. Working Mermaid diagram instruction from the built-in skill."""
    raw = (Path(__file__).parent / "skills" / "flat_working_diagram" / "SKILL.md").read_text(encoding="utf-8")
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            return parts[2].strip()
    return raw.strip()


def review_contract(
    *, scene_count: int, max_findings: int, check_plan: bool, include_keep: bool,
    include_diagram: bool = False,
    goal: str = "", item: str = "finding", open_critique: bool = False,
) -> str:
    """The shared goal, output format, and rules for a review card."""
    scope = "scene" if scene_count == 1 else "selection of scenes"
    if open_critique:
        goal_line = (
            goal or "Give feedback on what would most improve this {scope}, "
            "using the editorial lens (up to {max_findings} distinct points, most important first)."
        ).format(scope=scope, max_findings=max_findings, item=item)
        lines = [
            "The review guide below supplies the editorial lens; these instructions govern only "
            "citations, the cap, and edits.",
            goal_line,
            "Choose whatever issues matter most—structural, dramatic, character, or prose—without "
            "collapsing distinct points together.",
            "Anchor observations with exact quotes (italic blockquote, no ellipses) and a clickable link "
            "on the line below each quote, such as [03-the-harbor.md · Lines 18–20](manuscript/ch02/03-the-harbor.md#L18-L20), "
            "using each quoted scene's own file name and path.",
            "Whenever a change can be written directly as prose, give a drop-in **Before:** / **After:** rewrite: "
            "**Before:** (italic blockquote + link below) and **After:** Replace "
            "[03-the-harbor.md · Lines 18–20](manuscript/ch02/03-the-harbor.md#L18-L20): "
            "(or **After:** Insert after [03-the-harbor.md · Line 18](manuscript/ch02/03-the-harbor.md#L18):) "
            "as a plain blockquote; for larger cuts or restructures, a brief direction is fine.",
        ]
        voice_rule = "Suggested text keeps the scene's voice. Mark any new story fact as a possibility."
    else:
        goal = (goal or "Find the changes that would most improve this {scope}, and write each {item} "
                "as text the writer can paste.").format(scope=scope, item=item)
        lines = [
            "The review guide supplies the editorial lens; this format governs the output. "
            "If they conflict on format, follow this format.",
            f"{goal} Give up to {max_findings}, most important first.",
        ]
        subject = "the scene" if scene_count == 1 else "the selection"
        lines.append(f"Within the selected review and lanes, start with improvements to how {subject} works as a whole"
                     + (", including development across scenes" if scene_count > 1 else "")
                     + ". Then address individual passages and wording.")
        lines.append(
            f"For each {item}, under a short numbered heading:\n"
            "- A **Lane: <name> — <why>** line, using a selected lane's exact name "
            "(**Lanes:** with two names if it spans both).\n"
            "- **Before:** on its own line, then the passage quoted exactly in an italic blockquote, "
            "with its link on the line below it, such as [03-the-harbor.md · Lines 18–20](manuscript/ch02/03-the-harbor.md#L18-L20).\n"
            "- **Why:** the specific weakness or missed opportunity, and what the change improves for the reader.\n"
            "- **After:** Replace [03-the-harbor.md · Lines 18–20](manuscript/ch02/03-the-harbor.md#L18-L20):, then the replacement "
            "in a plain blockquote, ready to paste. For an addition, cite the insertion point instead: "
            "**After:** Insert after [03-the-harbor.md · Line 18](manuscript/ch02/03-the-harbor.md#L18):. For a cut, show how "
            "the passage reads after it.\n"
            "Every link uses the quoted scene's own file name and path; the file name above is only an example."
        )
        lines.append("When a finding requires changes in several places, group the connected edits under one finding "
                     "and write out each replacement or insertion.")
        voice_rule = "Replacement text keeps the scene's voice. Mark any new story fact as a possibility."
    rules = [
        "Quote exactly, with no ellipses, and link every quote, including lines from other scenes.",
        "Manuscript lines wrap mid-sentence. Before saying something never appears or is never set up, "
        "search for one distinctive word. If you can't check, say so.",
        voice_rule,
    ]
    if not check_plan:
        rules.append("Notes and frontmatter are background, not requirements.")
    if not include_keep:
        rules.append("Don't add a section on what works.")
    rules.append("Do not modify files.")
    lines.append("Rules:\n" + "\n".join("- " + rule for rule in rules))
    if check_plan:
        lines.append(_PLAN_CHECK_ON)
    if include_keep:
        lines.append(KEEP_RULE)
    if include_diagram:
        lines.append(diagram_rule())
    return "\n\n".join(lines)


# Notes outlive the plans they record. Comparing the draft with them is a pass
# the writer asks for; otherwise a stale note would lead every review.
_PLAN_CHECK_ON = """The writer asked to check the draft against their notes. When relevant notes,
frontmatter, or annotations explicitly identify a planned beat, setup, or
downstream dependency, compare that stated intention with the supplied draft,
including any setup this scene is meant to establish for a later one. Check whether the prose already
fulfills the note before flagging an omission. Report a confirmed omission in a
brief **Writer-plan gap** note, even if it is not one of the revision priorities,
and cite a nearby existing passage or insertion point. If a priority already
covers the gap, point to it in one line instead of repeating it. If the later
scene is not supplied, label its dependency as writer-reported, not verified.
Assess this gap against the writer's stated plan; a note is not a rule from the book."""

def craft_review_contract(
    action_id: str, *, focus: str = "", scene_count: int = 1, check_plan: bool = False,
    lane_ids: list[str] | None = None, max_findings: int = DEFAULT_MAX_FINDINGS,
    include_keep: bool = False, include_diagram: bool = False, open_critique: bool = False,
) -> str:
    guide = craft_guide(action_id)
    if not guide:
        return ""
    selected = craft_focus(action_id, focus) if focus else None
    selected_lanes = ([lane for lane in guide["lanes"] if lane["id"] in lane_ids]
                      if lane_ids is not None else [selected] if selected else guide["lanes"])
    if action_id == "craft_lamott":
        # Its keep/one-assignment format is the review itself.
        lines = [
            "Use the skill's brief keep/one-assignment format. Give one concrete starting point, "
            "not a critique checklist or mandatory replacement. Label it with a "
            "**Lane: <name> — <why>** line, using a selected lane's exact name.",
            KEEP_RULE,
            "Rules:\n- Quote exactly, with no ellipses, and link every quote, such as "
            "[03-the-harbor.md · Line 18](manuscript/ch02/03-the-harbor.md#L18).\n"
            "- Mark any new story fact as a possibility.\n"
            + ("" if check_plan else "- Notes and frontmatter are background, not requirements.\n")
            + "- Do not modify files.",
        ]
        if check_plan:
            lines.append(_PLAN_CHECK_ON)
        if include_diagram:
            lines.append(diagram_rule())
        lines.append(selected_lanes_instruction(selected_lanes, total_lanes=len(guide["lanes"])))
    else:
        lines = [review_contract(scene_count=scene_count, max_findings=max_findings,
                                 check_plan=check_plan, include_keep=include_keep,
                                 include_diagram=include_diagram,
                                 open_critique=open_critique)]
        lines.append(selected_lanes_instruction(selected_lanes, total_lanes=len(guide["lanes"]),
                                                open_critique=open_critique))
    if open_critique and action_id != "craft_lamott":
        lines.append(f"Selected book: {guide['book']} ({guide['author']})\nSelected lane briefs:")
        for lane in selected_lanes:
            lines.append(f"- {lane_name(lane)} — {lane['brief']}")
    else:
        lines.append(f"Selected book: {guide['book']}\nSelected book principles:")
        for lane in selected_lanes:
            lines.append(f"- {lane_name(lane)} — {lane['brief']}\nPrinciple: {lane['summary']}")
    return "\n\n".join(lines)


CRAFT_EXAMPLE_STYLES: dict[str, str] = {
    "default": "General literary or commercial fiction (not screenplay formatting).",
    "book": "Match the manuscript context supplied below (use its POV, setting texture, and voice or cast).",
    "literary": "Quiet literary fiction with understated gesture, image, and subtext.",
    "dialogue": "Dialogue-driven scene where spoken words and evasions carry the weight.",
    "interior": "Close interior POV anchored in concrete sensory perception and thought.",
    "tension": "High dramatic tension: stakes and obstacle the reader can see on the page, not implied backstory.",
}

# High/xhigh effort models routinely need well over a minute for one example;
# a short cap made "Fresh example" fail silently behind a toast.
CRAFT_EXAMPLE_TIMEOUT_S = 180.0

_CRAFT_EXAMPLE_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "flat": {"type": "string"},
        "working": {"type": "string"},
        "why": {"type": "string"},
    },
    "required": ["flat", "working", "why"],
    "additionalProperties": False,
}


def _scene_craft_context(repo_root: Path, scene_rel: str, cfg: object | None = None) -> str:
    """Return a compact, read-only manuscript context summary for *scene_rel* inside *repo_root*."""
    from .config import Config
    from .reentry import _clean_scene_path
    from .scenes import collect_scene_stats, filter_scenes, sort_scenes

    clean_rel = str(scene_rel or "").strip()
    if not clean_rel:
        raise FileNotFoundError("Missing scene path.")
    cfg_obj = cfg if isinstance(cfg, Config) else Config.load(repo_root)
    scenes = sort_scenes(
        filter_scenes(collect_scene_stats(repo_root, cfg_obj.manuscript_subdir, lexical=False), "all", cfg_obj),
        "path",
        False,
    )
    target = next(
        (sc for sc in scenes if _clean_scene_path(sc.path, cfg_obj) == clean_rel or str(sc.path) == clean_rel),
        None,
    )
    if target is None:
        raise FileNotFoundError(f"Scene not found: {clean_rel}")
    try:
        raw_text = (repo_root / target.path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise FileNotFoundError(f"Scene not readable: {clean_rel}") from exc
    if raw_text.startswith("---"):
        parts = raw_text.split("---", 2)
        prose_body = parts[2].strip() if len(parts) == 3 else raw_text
    else:
        prose_body = raw_text.strip()
    excerpt = " ".join(prose_body.split())[:900]
    fm = target.frontmatter if isinstance(target.frontmatter, dict) else {}
    pov = str(fm.get("pov") or "").strip()
    place = str(fm.get("place") or fm.get("location") or "").strip()
    raw_chars = fm.get("characters")
    chars_list = [str(c).strip() for c in raw_chars[:6] if str(c or "").strip()] if isinstance(raw_chars, list) else []
    goal = str(fm.get("goal") or "").strip()
    conflict = str(fm.get("conflict") or "").strip()
    bits = [
        f"Title: {target.title or Path(target.path).stem}",
        f"Chapter: {target.chapter}" if target.chapter else "",
        f"POV: {pov}" if pov else "",
        f"Place: {place}" if place else "",
        f"Characters: {', '.join(chars_list)}" if chars_list else "",
        f"Goal: {goal}" if goal else "",
        f"Conflict: {conflict}" if conflict else "",
        f"Voice/excerpt sample: {excerpt}" if excerpt else "",
    ]
    return "\n".join(line for line in bits if line)


def build_craft_example_prompt(
    guide: dict,
    lane: dict,
    *,
    style: str = "default",
    previous: list[str] | None = None,
    scene_context: str = "",
) -> str:
    """Build a focused prompt to generate one fresh Flat / Working example pair for a craft lane."""
    clean_style = style if style in CRAFT_EXAMPLE_STYLES else "default"
    style_note = CRAFT_EXAMPLE_STYLES[clean_style]
    title = str(lane.get("title") or lane.get("tab") or "Craft technique").strip()
    book = str(guide.get("book") or "").strip()
    author = str(guide.get("author") or "").strip()
    brief = str(lane.get("brief") or "").strip()
    # lane["why"] explains the built-in example (its names and props), which
    # steered agents into remixing that scene; teach from the general principle.
    principle = str(lane.get("summary") or "").strip()
    spot = str(lane.get("spot") or "").strip()
    fix = str(lane.get("fix") or "").strip()

    lines = [
        "Write one original Flat vs. Working micro-example that teaches this fiction craft technique to a writer.",
        f"Craft technique: {title}" + (f" (from {book}, {author})" if book else ""),
        f"Technique brief: {brief}" if brief else "",
        f"Underlying principle: {principle}" if principle else "",
        f"How to spot the flat version: {spot}" if spot else "",
        f"The fix: {fix}" if fix else "",
        f"Target register/style: {style_note}",
        "Clarity comes first. A reader should understand both versions on a single read, "
        "with no puzzle to solve:\n"
        "- Pick a plain, familiar situation; a clever premise competes with the lesson.\n"
        "- Flat and Working are the SAME moment, characters, and goal. Working changes only "
        "what the technique changes, so the contrast is the point.\n"
        "- Flat must clearly lack the technique, not show a weaker form of it.\n"
        "- Everything the reader needs is on the page: no unexplained props, documents, "
        "history, or insider knowledge.\n"
        "- Spell out the key move instead of hinting at it; subtext is fine only if the "
        "surface action is clear.\n"
        "- At most two named characters; every pronoun has one obvious referent.\n"
        "- Plain, concrete sentences. Do not compress several beats into one sentence.",
    ]
    if clean_style == "book" and scene_context:
        lines.append(
            "Manuscript context (match this setting/voice/characters naturally without quoting existing lines verbatim):\n"
            + scene_context
        )
    avoid = [str(lane.get("flat") or "").strip(), str(lane.get("working") or "").strip()]
    if previous:
        avoid.extend(str(p).strip() for p in previous[:4] if str(p or "").strip())
    avoid = [a for a in avoid if a]
    if avoid:
        lines.append(
            "Use a different situation and different names from these earlier examples:\n"
            + "\n".join(f"- {a[:220]}" for a in avoid)
        )
    lines.append(
        'Return ONLY a JSON object with exact keys "flat", "working", and "why":\n'
        '- "flat": 1-3 short sentences (20-50 words) showing the moment without the technique.\n'
        '- "working": 1-3 short sentences (20-55 words): the same moment with the technique clearly at work.\n'
        '- "why": 1-2 plain sentences (18-45 words) naming exactly what changed between the two and why it works.'
    )
    return "\n\n".join(part for part in lines if part)


def generate_craft_example(
    repo_root: Path,
    *,
    guide_id: str,
    lane_id: str,
    style: str = "default",
    scene_path: str = "",
    agent: str = "",
    model: str = "",
    effort: str = "",
    previous: list[str] | None = None,
    discuss_manager: object | None = None,
    cfg: object | None = None,
) -> dict[str, object]:
    """Generate one fresh Flat / Working / Why craft example using the configured local agent."""
    from .config import Config
    from .discuss import _OneOff
    from .reentry import _parse_reentry_json

    guide = craft_guide(str(guide_id or "").strip())
    if not guide:
        raise ValueError(f"Unknown craft guide: {guide_id}")
    lane = craft_focus(guide["id"], str(lane_id or "").strip())
    if not lane:
        raise ValueError(f"Unknown craft lane '{lane_id}' in '{guide['id']}'")

    clean_style = str(style or "default").strip().lower()
    if clean_style not in CRAFT_EXAMPLE_STYLES:
        clean_style = "default"

    cfg_obj = cfg if isinstance(cfg, Config) else Config.load(repo_root)
    scene_ctx = ""
    if clean_style == "book" and str(scene_path or "").strip():
        scene_ctx = _scene_craft_context(repo_root, str(scene_path), cfg=cfg_obj)

    chosen_agent = str(agent or "").strip().lower()
    if not chosen_agent and discuss_manager is not None and hasattr(discuss_manager, "agents"):
        available = [a["id"] for a in discuss_manager.agents() if a.get("available")]
        chosen_agent = cfg_obj.discuss.agent if cfg_obj.discuss.agent in available else (available[0] if available else "")
    chosen_agent = chosen_agent or cfg_obj.discuss.agent or "claude"

    if discuss_manager is None or not hasattr(discuss_manager, "_client_for"):
        raise RuntimeError("No discuss manager available to generate craft example.")
    client = discuss_manager._client_for(chosen_agent)
    if not client:
        raise RuntimeError(f"Agent '{chosen_agent}' client could not be started.")

    prompt = build_craft_example_prompt(
        guide,
        lane,
        style=clean_style,
        previous=previous,
        scene_context=scene_ctx,
    )
    thread_params: dict[str, object] = {
        "cwd": str(repo_root),
        "approvalPolicy": "never",
        "ephemeral": True,
    }
    if chosen_agent == "claude":
        thread_params["tools"] = []
        thread_params["settingSources"] = []
        thread_params["mcpServers"] = {}
    elif chosen_agent == "codex":
        thread_params["config"] = {"project_doc_max_bytes": 0}

    started = client.request("thread/start", thread_params)
    thread = started.get("thread") if isinstance(started, dict) and isinstance(started.get("thread"), dict) else {}
    thread_id = str(thread.get("id") or "")
    if not thread_id:
        raise RuntimeError(f"Failed to start thread for agent '{chosen_agent}'.")

    clean_model = str(model or "").strip()
    clean_effort = str(effort or "").strip().lower()
    turn_params: dict[str, object] = {
        "threadId": thread_id,
        "input": [{"type": "text", "text": prompt}],
        "cwd": str(repo_root),
        "approvalPolicy": "never",
        "sandboxPolicy": {"type": "readOnly", "networkAccess": False},
        "mayWrite": False,
        "outputSchema": _CRAFT_EXAMPLE_SCHEMA,
    }
    if clean_model:
        turn_params["model"] = clean_model
    if clean_effort:
        turn_params["effort"] = clean_effort

    key = discuss_manager._thread_key(chosen_agent, thread_id)
    holder = _OneOff()
    discuss_manager._one_offs[key] = holder
    try:
        client.request("turn/start", turn_params)
        if not holder.done.wait(timeout=CRAFT_EXAMPLE_TIMEOUT_S):
            raise TimeoutError(
                f"Agent '{chosen_agent}' took longer than {int(CRAFT_EXAMPLE_TIMEOUT_S)}s generating a craft example. "
                "Try a lower effort setting."
            )
        if getattr(holder, "error", ""):
            raise RuntimeError(str(holder.error))
        raw_output = (holder.text or holder.draft or "").strip()
        parsed = _parse_reentry_json(raw_output, agent=chosen_agent)
        flat = " ".join(str(parsed.get("flat") or "").split())[:600]
        working = " ".join(str(parsed.get("working") or "").split())[:600]
        why = " ".join(str(parsed.get("why") or "").split())[:600]
        if not flat or not working or not why:
            raise ValueError(f"Agent '{chosen_agent}' returned incomplete craft example fields.")
        return {
            "ok": True,
            "guide_id": guide["id"],
            "lane_id": lane["id"],
            "style": clean_style,
            "flat": flat,
            "working": working,
            "why": why,
            "agent": chosen_agent,
            "model": clean_model,
            "effort": clean_effort,
        }
    finally:
        discuss_manager._one_offs.pop(key, None)
        discard = getattr(client, "discard_ephemeral_thread", None)
        if callable(discard):
            try:
                discard(thread_id)
            except Exception:
                pass
