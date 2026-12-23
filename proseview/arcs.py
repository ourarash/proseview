"""Arcs: one relationship or one character, followed across the scenes they share.

The writer picks who an arc follows and what its line measures (closeness by
default, or trust, power, or a measure in their own words with two named
ends). An agent reads each shared scene and rates it on that line, with one
reason and a quote checked against the text. The writer marks the turns; the
agent never picks them. For each turn, a second step reads the earlier scenes
of the arc and finds what leads up to it, and the Links that end in the turn's
scene are shown with them.

Everything lives in ``.proseview/arcs.json``. A scene is read again only when
its text or the arc's line changes. A value the writer sets by hand is kept.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from typing import Any

from .config import Config
from .repo import atomic_write_text, read_repo_text
from .scenes import iter_scene_paths, resolve_manuscript_dir, split_frontmatter
from . import setup_links as links

SCHEMA_VERSION = 1
SUGGEST_MAX = 6
NAME_MAX = 80
LABEL_MAX = 160
END_MAX = 60
TURN_MAX = 80
REASON_MAX = 400
QUOTE_MAX = 400
#: Earlier scenes sent with one turn, nearest first, and words kept from each.
#: Whole scenes on purpose: a lead-up can be one line anywhere in them. The
#: most this sends, about 36,000 words, fits in one request.
LEADUP_SCENES = 14
LEADUP_WORDS = 2600
#: Earlier scenes, nearest first, counted as "just before" a turn when the
#: verdict step is asked whether its preparation reaches back further.
NEAR = 3
VERDICTS = ("set up", "thin", "not set up")

#: "two" is kept so arcs saved with it still open; new arcs use "one" or "each".
SHAPES = ("one", "two", "each")

#: Measures offered in the form. Ends with {a} and {b} take the arc's names.
MEASURES: dict[str, dict[str, str]] = {
    "close": {"name": "Closeness", "lo": "apart", "hi": "close", "shape": "one", "pair": "1",
              "guide": "How close the two feel in the scene: who reaches out, what they hide from each other, how warm or cold they are on the page."},
    "trust": {"name": "Trust", "lo": "suspicious", "hi": "trusting", "shape": "one", "pair": "1",
              "guide": "How much each believes the other. A lie told or found out moves it most."},
    "power": {"name": "Power", "lo": "{b} has the upper hand", "hi": "{a} has the upper hand", "shape": "one", "pair": "1",
              "guide": "Who holds the upper hand in the scene, and who needs something from whom."},
    "wants": {"name": "Wanting each other", "lo": "doesn't want the other", "hi": "wants the other badly", "shape": "each", "pair": "1",
              "guide": "How much each one wants the other in the scene, rated separately for each, so a gap shows."},
    "want": {"name": "Nearness to what they want", "lo": "far from it", "hi": "has it", "shape": "one", "pair": "",
             "guide": "How near the character is to what they most want, and what stands in the way."},
    "lie": {"name": "Hold on their lie", "lo": "lets it go", "hi": "holds on to it", "shape": "one", "pair": "",
            "guide": "How firmly the character believes the false idea about themselves that the story tests."},
    "custom": {"name": "Your own", "lo": "", "hi": "", "shape": "one", "pair": "",
               "guide": ""},
}

RATE_PROMPT = """You are reading one scene of a novel for its author. Rate the scene on one line that follows {who} across the book.
The line measures: {measure}
Bottom of the line (0): {lo}. Top of the line (100): {hi}.{extra}
Rate only what this scene shows on the page, not what you expect later. Use the whole range: most scenes are not at either end.
confidence, 0 to 100: how plainly the scene shows it. Low when one of them is offstage or the scene barely touches the line.
reason: one plain sentence for the writer, under 30 words, naming the people and what happens. Do not mention scores or the line.
quote: the words the rating rests on, copied exactly from the scene, one unbroken passage under 25 words.
Return only JSON: {{"value":0,{value_b}"confidence":0,"reason":"...","quote":"..."}}

SCENE ({note}):
"""

LEADUP_PROMPT = """Below is a turn in a novel: a scene where the line that follows {who} changes sharply ({turn}). The line measures {measure}.
Before it are earlier scenes from the same book, numbered. Find what in the earlier scenes prepares this turn, so that a reader feels it was coming: a doubt planted, a wound left open, a promise, a lie, a habit, a person or object introduced, a pressure building.
Only specific things that the turn's scene picks up, not a shared theme. Up to 8, strongest first. Leave the list empty when nothing earlier prepares it.
kind: "lead-up" for something that builds toward the turn, "echo" for a line, image or gesture the turn's scene repeats with a new meaning.
confidence, 0 to 100: how sure you are that a careful reader would feel this preparing the turn.
what: under 8 words. reason: one plain sentence under 30 words for the writer, naming people and things.
from_quote: exact words from that earlier scene, under 20 words. to_quote: exact words from the turn's scene that it leads to, under 20 words.
Return only JSON: {{"leadups":[{{"scene":1,"kind":"lead-up","confidence":0,"what":"...","reason":"...","from_quote":"...","to_quote":"..."}}]}}
"""

VERDICT_PROMPT = """You are a careful editor judging one turn in a novel for its author: {turn} (in the scene "{scene}"). The line that follows {who} measures {measure}.
Decide whether the book has earned this turn before the reader reaches its scene. Be strict. Most published novels earn their big turns; most drafts leave at least one thin.
1. who: whose choice or change makes the turn.
2. Does the reader, before this scene, have a reason inside the story for that person to do it: a want, a wound, a fear, a resentment or a pattern of behaviour that this turn follows from? Pushes that arrive on the day (a drug, a rejection, a friend's dare, an opportunity, an accident) explain how it happens, not why this person does it, and do not count as motive on their own. Lead-ups that only bring the people, place or objects together do not count as motive either.
3. Does that preparation reach back before the last {near} shared scenes ahead of the turn, or does it all arrive just before?
verdict: "set up" when a reader would feel the turn follows from who this person is and what has happened, prepared well before the last few scenes. "thin" when there is some preparation, but the motive is weak, comes only from outside pushes, or arrives only just before. "not set up" when nothing earlier gives a reason.
reason: one plain sentence for the writer, under 35 words, naming people and scenes. missing: when not set up, what the reader lacks, under 25 words; else "".
Return only JSON: {{"who":"...","verdict":"thin","reason":"...","missing":"..."}}
"""

ENDS_PROMPT = """A novelist wants a line across their book that measures: "{label}". It follows {who}, scene by scene.
Suggest names for the two ends of that line and its shape.
lo: the bottom end, under 6 words. hi: the top end, under 6 words.
shape: "one" for a single line; "each" when the two people should each get their own line because they can feel differently.
Return only JSON: {{"lo":"...","hi":"...","shape":"one"}}
"""

RATE_SCHEMA = {"type": "object", "additionalProperties": False,
               "required": ["value", "value_b", "confidence", "reason", "quote"],
               "properties": {"value": {"type": "integer"}, "value_b": {"type": "integer"}, "confidence": {"type": "integer"},
                              "reason": {"type": "string"}, "quote": {"type": "string"}}}
LEADUP_SCHEMA = links._schema(leadups={"scene": "integer", "kind": "string", "confidence": "integer", "what": "string",
                                       "reason": "string", "from_quote": "string", "to_quote": "string"})
VERDICT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["who", "verdict", "reason", "missing"],
                  "properties": {"who": {"type": "string"}, "verdict": {"type": "string"}, "reason": {"type": "string"}, "missing": {"type": "string"}}}
ENDS_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["lo", "hi", "shape"],
               "properties": {"lo": {"type": "string"}, "hi": {"type": "string"}, "shape": {"type": "string"}}}


class ArcsError(ValueError):
    """A request the writer can fix."""


_jobs: dict[str, dict[str, Any]] = {}
#: The same lock as Links: its workers run an arc's requests, and change the job.
_guard = links._guard


def store_path(root: Path) -> Path:
    return Path(root) / ".proseview" / "arcs.json"


def _load(root: Path) -> dict[str, Any]:
    empty: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "arcs": [], "using": {}}
    path = store_path(root)
    if not path.is_file():
        return empty
    try:
        data = json.loads(read_repo_text(path))
    except (OSError, ValueError) as exc:
        # Turns and hand-set values live here, so never write over an unreadable file.
        raise ArcsError("Could not read .proseview/arcs.json. Fix or move that file, then try again.") from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise ArcsError("The saved arcs were made by a different version of Proseview.")
    for name, blank in empty.items():
        if not isinstance(data.get(name), type(blank)):
            data[name] = blank
    data["arcs"] = [a for a in data["arcs"] if isinstance(a, dict) and a.get("id")]
    return data


def _save(root: Path, data: dict[str, Any]) -> None:
    path = store_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps(data, indent=1, ensure_ascii=False))


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ── who is in each scene ────────────────────────────────────────────────────

_REMOTE = re.compile(r"\s*\((?:by |on |over |via )?[^)]*\)\s*$")


def _cast_of(fields: dict[str, Any]) -> dict[str, str]:
    """Names in the scene's ``characters:`` list: "here", or "remote" for an
    entry like "Shadi (by text)"."""
    raw = fields.get("characters")
    out: dict[str, str] = {}
    for item in raw if isinstance(raw, list) else []:
        text = _clean(item, NAME_MAX)
        if not text:
            continue
        name = _REMOTE.sub("", text).strip()
        if not name:
            continue
        here = "remote" if name != text else "here"
        if out.get(name) != "here":
            out[name] = here
    return out


class _Place:
    def __init__(self, index: int, path: str, fields: dict[str, Any]) -> None:
        self.index = index
        self.path = path
        self.cast = _cast_of(fields)
        self.title = str(fields.get("title") or path)
        chapter = fields.get("chapter")
        self.chapter = str(chapter) if chapter not in (None, "") else (path.split("/")[0] if "/" in path else "")
        number = fields.get("scene")
        self.number = number if links.is_whole(number) else None
        self.status = str(fields.get("status") or "")


def _places(root: Path, cfg: Config) -> list[_Place]:
    base = resolve_manuscript_dir(Path(root), cfg.manuscript_subdir)
    out: list[_Place] = []
    for path in iter_scene_paths(base):
        try:
            fields, _ = split_frontmatter(read_repo_text(path))
        except (OSError, UnicodeDecodeError):
            continue
        out.append(_Place(len(out), path.relative_to(base).as_posix(), fields if isinstance(fields, dict) else {}))
    return out


def suggestions(places: list[_Place], taken: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pairs that share the most scenes, from the scenes' frontmatter alone."""
    counts: dict[tuple[str, str], list[int]] = {}
    for place in places:
        for a, b in combinations(sorted(place.cast), 2):
            row = counts.setdefault((a, b), [0, 0])
            row[0] += 1
            if place.cast[a] == "remote" or place.cast[b] == "remote":
                row[1] += 1
    have = {tuple(sorted((x.get("a", ""), x.get("b", "")))) for x in taken}
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1][0], kv[0]))
    return [{"a": a, "b": b, "scenes": n, "remote": remote} for (a, b), (n, remote) in ranked
            if n >= 2 and (a, b) not in have][:SUGGEST_MAX]


def cast(places: list[_Place]) -> list[dict[str, Any]]:
    seen: dict[str, int] = {}
    for place in places:
        for name in place.cast:
            seen[name] = seen.get(name, 0) + 1
    return [{"name": n, "scenes": c} for n, c in sorted(seen.items(), key=lambda kv: (-kv[1], kv[0]))]


def _shared(arc: dict[str, Any], places: list[_Place]) -> list[tuple[_Place, str]]:
    """The arc's scenes in reading order, each "both", or "one" when one of them
    is only there by text, email or mention."""
    out = []
    for place in places:
        a = place.cast.get(arc["a"])
        b = place.cast.get(arc["b"]) if arc.get("b") else "here"
        if a and b:
            out.append((place, "both" if a == b == "here" else "one"))
    return out


# ── arcs ────────────────────────────────────────────────────────────────────


def _signature(arc: dict[str, Any]) -> str:
    """What a rating depends on besides the scene: change any of it and every
    scene is read again."""
    return "|".join(str(arc.get(k, "")) for k in ("a", "b", "measure", "label", "lo", "hi", "shape"))


def _short(name: str) -> str:
    """The last name of someone listed with a title, for the names of a line's
    ends. The form does the same (fill in lazy/arcs.js)."""
    return name.split(" ")[-1] if re.match(r"(Professor|Dr\.) ", name) else name


def _arc_from(body: dict[str, Any], places: list[_Place], arcs: list[dict[str, Any]]) -> dict[str, Any]:
    names = {p for place in places for p in place.cast}
    a, b = _clean(body.get("a"), NAME_MAX), _clean(body.get("b"), NAME_MAX)
    if a not in names:
        raise ArcsError("Choose who the arc follows")
    if b == a:
        b = ""
    if b and b not in names:
        raise ArcsError("Choose the second character, or no one")
    measure = str(body.get("measure") or ("close" if b else "want"))
    if measure not in MEASURES:
        raise ArcsError("Choose what the line measures")
    preset = MEASURES[measure]
    if preset["pair"] and not b:
        raise ArcsError(f"{preset['name']} needs two characters")
    label = _clean(body.get("label"), LABEL_MAX) if measure == "custom" else preset["name"]
    if not label:
        raise ArcsError("Say in one line what goes up and down")
    fill = {"a": _short(a), "b": _short(b)}
    lo = _clean(body.get("lo"), END_MAX) or preset["lo"].format(**fill)
    hi = _clean(body.get("hi"), END_MAX) or preset["hi"].format(**fill)
    if not lo or not hi:
        raise ArcsError("Name both ends of the line")
    shape = str(body.get("shape") or preset["shape"])
    if shape not in ("one", "each") or (shape == "each" and not b):
        shape = "one"
    arc = {"id": uuid.uuid4().hex[:10], "a": a, "b": b, "measure": measure, "label": label, "lo": lo, "hi": hi,
           "shape": shape, "created": _now(), "scenes": {}, "turns": [], "leadups": {}, "dismissed": []}
    if not _shared(arc, places):
        raise ArcsError(f"{a} and {b} share no scenes" if b else f"{a} is in no scene's characters")
    if any(_signature(x) == _signature(arc) for x in arcs):
        raise ArcsError("That arc already exists")
    return arc


def _find(data: dict[str, Any], arc_id: Any) -> dict[str, Any]:
    arc = next((x for x in data["arcs"] if x.get("id") == arc_id), None)
    if arc is None:
        raise ArcsError("That arc is gone. Reload to see the current ones.")
    return arc


def _name(arc: dict[str, Any]) -> str:
    return f"{arc['a']} and {arc['b']}" if arc.get("b") else arc["a"]


def _scene_view(place: _Place, presence: str, entry: dict[str, Any] | None, scene: links._Scene | None) -> dict[str, Any]:
    entry = entry or {}
    view = {"path": place.path, "title": place.title, "chapter": place.chapter, "number": place.number,
            "presence": presence, "sketch": place.status == "sketch" or (scene is not None and scene.word_count < links.MIN_WORDS)}
    if "value" in entry:
        view.update({k: entry[k] for k in ("value", "value_b", "confidence", "reason", "quote", "source") if k in entry})
        view["stale"] = scene is not None and entry.get("hash") != scene.hash
        view["line"] = scene.find(entry.get("quote", "")) if scene is not None and entry.get("quote") else None
    return view


def _links_into(root: Path, path: str) -> list[dict[str, Any]]:
    """Saved Links whose payoff is in *path*, as lead-ups."""
    try:
        saved = links._load(root)["links"]
    except links.SetupLinksError:
        return []
    out = []
    for link in saved:
        if link.get("payoff", {}).get("path") != path:
            continue
        out.append({"id": "link-" + link["id"], "from": dict(link["setup"]), "to": dict(link["payoff"]),
                    "kind": link.get("kind") or "setup", "confidence": link.get("confidence"), "what": link.get("what", ""),
                    "reason": link.get("reason", ""), "source": "links"})
    return out


def _flag(arc: dict[str, Any], path: str) -> dict[str, Any]:
    """The agent's verdict on whether the turn is earned, once lead-ups were
    checked. No verdict, no flag: the lead-ups are shown on their own."""
    v = (arc.get("verdicts") or {}).get(path)
    if not isinstance(v, dict) or v.get("verdict") not in VERDICTS:
        return {}
    level = "ok" if v["verdict"] == "set up" else "thin"
    # An opinion, worded as one: it can differ from one run to the next.
    title = {"set up": "Reads as set up", "thin": "Reads as thinly set up", "not set up": "Reads as not set up yet"}[v["verdict"]]
    text = " ".join(x for x in (v.get("reason", ""), ("What may be missing: " + v["missing"]) if v.get("missing") and level == "thin" else "") if x)
    return {"level": level, "title": title, "text": text, "who": v.get("who", "")}


def get_arcs(root: Path) -> dict[str, Any]:
    # Reads the scenes and the saved Links afresh each time, on purpose: a book
    # of 65 scenes takes under 30 ms, and nothing cached can go stale.
    cfg = Config.load(root)
    with _guard:
        job = job_status(root)
        data = _load(root)
    places = _places(root, cfg)
    order = {p.path: p.index for p in places}
    texts = links._read_scenes(root, cfg)
    arcs = []
    for arc in data["arcs"]:
        shared = _shared(arc, places)
        sig = _signature(arc)
        scenes = [_scene_view(p, presence, arc["scenes"].get(p.path), texts.get(p.path)) for p, presence in shared]
        pending = [s["path"] for s in scenes if not s["sketch"] and not _is_rated(arc, s["path"], texts, sig)]
        turns = []
        for t in arc["turns"]:
            if t.get("path") not in order:
                continue
            found = [dict(x) for x in arc["leadups"].get(t["path"], []) if x.get("id") not in arc["dismissed"]]
            found += [x for x in _links_into(root, t["path"]) if x["from"]["path"] in order and x["id"] not in arc["dismissed"]]
            for x in found:
                for end in ("from", "to"):
                    scene = texts.get(x[end]["path"])
                    x[end]["line"] = scene.find(x[end]["quote"]) if scene else None
                    x[end]["title"] = scene.title if scene else x[end]["path"]
            found.sort(key=lambda x: (order.get(x["from"]["path"], 0), -(x.get("confidence") or 0)))
            turns.append({"path": t["path"], "name": t["name"], "leadups": found,
                          "checked": t["path"] in arc["leadups"],
                          "flag": _flag(arc, t["path"])})
        arcs.append({**{k: arc[k] for k in ("id", "a", "b", "measure", "label", "lo", "hi", "shape", "created")},
                     "name": _name(arc), "scenes": scenes, "turns": turns, "pending": pending,
                     "unchecked": [t["path"] for t in arc["turns"] if t.get("path") in order and not _leadups_fresh(arc, t["path"], texts)]})
    return {"ok": True, "arcs": arcs, "suggestions": suggestions(places, data["arcs"]), "cast": cast(places),
            "measures": [{"id": k, **{x: v[x] for x in ("name", "lo", "hi", "shape", "guide")}, "pair": bool(v["pair"])}
                         for k, v in MEASURES.items()],
            "using": _using(cfg, data), "job": job}


def _is_rated(arc: dict[str, Any], path: str, texts: dict[str, links._Scene], sig: str) -> bool:
    entry = arc["scenes"].get(path) or {}
    if entry.get("source") == "writer":
        return True
    scene = texts.get(path)
    return bool(scene) and entry.get("hash") == scene.hash and entry.get("sig") == sig


def _leadups_fresh(arc: dict[str, Any], path: str, texts: dict[str, links._Scene]) -> bool:
    mark = arc.get("leadup_marks", {}).get(path)
    scene = texts.get(path)
    # Turns checked before verdicts existed are checked again for one.
    return bool(mark and scene and mark == scene.hash and path in arc.get("verdicts", {}))


def _using(cfg: Config, data: dict[str, Any]) -> dict[str, str]:
    return data["using"] or {"agent": cfg.beatmap.agent or "claude", "model": cfg.beatmap.model, "effort": ""}


def read_scene(root: Path, arc_id: str, path: str) -> dict[str, Any]:
    """One scene of an arc, paragraph by paragraph, with the words its value rests on marked."""
    data = _load(root)
    arc = _find(data, arc_id)
    texts = links._read_scenes(root, Config.load(root))
    if path not in texts:
        raise ArcsError("That scene is gone. Reload to see the current ones.")
    quote = (arc["scenes"].get(path) or {}).get("quote") or ""
    return {"ok": True, "path": path, "paragraphs": links._marked(texts[path].text, quote)}


def read_passages(root: Path, arc_id: str, turn: str, leadup_id: str) -> dict[str, Any]:
    arc = next((x for x in get_arcs(root)["arcs"] if x["id"] == arc_id), None)
    t = next((x for x in (arc or {}).get("turns", []) if x["path"] == turn), None)
    item = next((x for x in (t or {}).get("leadups", []) if x["id"] == leadup_id), None)
    texts = links._read_scenes(root, Config.load(root))
    if item is None or item["from"]["path"] not in texts or item["to"]["path"] not in texts:
        raise ArcsError("That lead-up is gone. Reload to see the current ones.")
    return {"ok": True, "from": links._marked(texts[item["from"]["path"]].text, item["from"]["quote"]),
            "to": links._marked(texts[item["to"]["path"]].text, item["to"]["quote"])}


# ── editing ─────────────────────────────────────────────────────────────────

#: What every chat is told, so it can read the arcs, propose changes and try a what if.
CHAT_NOTE = (
    "Arcs: the writer's arcs are in .proseview/arcs.json, when it exists (git-ignored; read it directly). Each arc in "
    "\"arcs\" has \"id\", \"a\" and \"b\" (who it follows; b is empty for one character), \"label\" (what the line "
    "measures), \"lo\" and \"hi\" (the names of its two ends, 0 and 100), \"shape\" (\"one\"; \"two\": 50 means even; "
    "\"each\": value is a's and value_b is b's), \"scenes\" (scene path to the agent's \"value\", \"confidence\", "
    "\"reason\" and \"quote\") and \"turns\" (scene path and name, marked by the writer) with \"leadups\" per turn path. "
    "When the writer asks to mark or unmark a turn or change a scene's value, never edit that file: output one "
    "```proseview:arcs-patch block: {\"arc\": \"id\", \"turns\": [{\"path\": \"...\", \"name\": \"...\"}], \"unturn\": [\"path\"], "
    "\"values\": [{\"path\": \"...\", \"value\": 40, \"reason\": \"...\"}]} with only the keys you need. It shows as a card, "
    "and nothing changes until the writer clicks Apply. "
    "When the writer asks \"what if\" about a change to the story, read the scenes involved, answer in a sentence or two, "
    "then output one ```proseview:arc-whatif block: {\"arc\": \"id\", \"turn\": \"turn scene path\", \"title\": \"What if ...\", "
    "\"verdict\": \"set up\" or \"still thin\" or another two-word verdict, \"before\": \"thin\", \"facts\": [{\"k\": \"Touches\", "
    "\"v\": \"...\"}], \"points\": [{\"path\": \"existing scene path\", \"value\": 60} or {\"after\": \"scene path\", \"title\": "
    "\"new beat\", \"value\": 68}], \"leadups\": [{\"from\": {\"path\": \"...\", \"quote\": \"exact words\"} or {\"draft\": \"a "
    "new line you propose\", \"after\": \"scene path\"}, \"to\": {\"path\": \"...\", \"quote\": \"exact words\"} or {\"draft\": "
    "\"...\", \"replaces\": \"exact words it replaces\"}, \"what\": \"...\", \"reason\": \"...\"}], \"plan\": \"markdown for a plan: "
    "the result and - [ ] checklist items\"}. Draft lines are yours and must be marked as drafts; every quote must be "
    "exact words from the scene. The card can show the change on the arc and add it to a plan. Never edit scenes for a what if."
)
PATCH_MAX = 60


def _apply_patch(data: dict[str, Any], patch: Any, places: dict[str, _Place]) -> dict[str, Any]:
    patch = patch if isinstance(patch, dict) else {}
    arc = _find(data, patch.get("arc"))
    # One change for each scene, the last one given, so an undo has one to take back.
    turns = list({str(x.get("path")): x for x in patch.get("turns") or [] if isinstance(x, dict)}.values())
    unturn = list(dict.fromkeys(str(x) for x in patch.get("unturn") or []))
    values = list({str(x.get("path")): x for x in patch.get("values") or [] if isinstance(x, dict)}.values())
    if not 0 < len(turns) + len(unturn) + len(values) <= PATCH_MAX:
        raise ArcsError(f"Send between 1 and {PATCH_MAX} changes")
    back: dict[str, Any] = {"arc": arc["id"], "turns": [], "unturn": [], "values": []}
    for path in unturn:
        old = next((t for t in arc["turns"] if t["path"] == path), None)
        if old is None:
            raise ArcsError("One of those turns is not marked")
        arc["turns"].remove(old)
        back["turns"].append(dict(old))
    for t in turns:
        path, name = str(t.get("path") or ""), _clean(t.get("name"), TURN_MAX)
        if path not in places:
            raise ArcsError("One of those turns is not a scene in this book")
        if not name:
            raise ArcsError("Give each turn a name")
        old = next((x for x in arc["turns"] if x["path"] == path), None)
        if old:
            back["turns"].append(dict(old))
            old["name"] = name
        else:
            arc["turns"].append({"path": path, "name": name})
            back["unturn"].append(path)
    for v in values:
        path, value = str(v.get("path") or ""), v.get("value")
        if path not in places or not links.is_whole(value) or not 0 <= value <= 100:
            raise ArcsError("Each value needs a scene and a number from 0 to 100")
        old = arc["scenes"].get(path)
        back["values"].append({"path": path, "restore": old})
        entry = dict(old or {})
        entry.update({"value": value, "source": "writer"})
        if links.is_whole(v.get("value_b")):
            entry["value_b"] = max(0, min(100, v["value_b"]))
        if v.get("reason"):
            entry["reason"] = _clean(v["reason"], REASON_MAX)
        arc["scenes"][path] = entry
    arc["turns"].sort(key=lambda t: places[t["path"]].index if t["path"] in places else 0)
    return {k: v for k, v in back.items() if v}


def _undo_patch(data: dict[str, Any], back: dict[str, Any], places: dict[str, _Place]) -> None:
    arc = _find(data, back.get("arc"))
    for path in back.get("unturn") or []:
        arc["turns"] = [t for t in arc["turns"] if t["path"] != path]
    for t in back.get("turns") or []:
        arc["turns"] = [x for x in arc["turns"] if x["path"] != t.get("path")] + [t]
    for v in back.get("values") or []:
        if v.get("restore"):
            arc["scenes"][v["path"]] = v["restore"]
        else:
            arc["scenes"].pop(v["path"], None)
    arc["turns"].sort(key=lambda t: places[t["path"]].index if t["path"] in places else 0)


def edit_arcs(root: Path, body: dict[str, Any]) -> dict[str, Any]:
    action = str(body.get("action") or "")
    extra: dict[str, Any] = {}
    cfg = Config.load(root)
    with _guard:
        data = _load(root)
        places = _places(root, cfg)
        by_path = {p.path: p for p in places}
        if action == "create":
            arc = _arc_from(body, places, data["arcs"])
            data["arcs"].append(arc)
            extra["id"] = arc["id"]
        elif action == "delete":
            data["arcs"].remove(_find(data, body.get("id")))
        elif action == "turn":
            arc = _find(data, body.get("id"))
            path, name = str(body.get("path") or ""), _clean(body.get("name"), TURN_MAX)
            if path not in by_path:
                raise ArcsError("Choose a scene")
            arc["turns"] = [t for t in arc["turns"] if t["path"] != path]
            if name:
                arc["turns"].append({"path": path, "name": name})
                arc["turns"].sort(key=lambda t: by_path[t["path"]].index if t["path"] in by_path else 0)
        elif action == "dismiss":
            arc = _find(data, body.get("id"))
            lid = str(body.get("leadup") or "")
            if lid and lid not in arc["dismissed"]:
                arc["dismissed"].append(lid)
        elif action == "restore":
            arc = _find(data, body.get("id"))
            arc["dismissed"] = [x for x in arc["dismissed"] if x != body.get("leadup")]
        elif action == "patch":
            extra["undo"] = _apply_patch(data, body.get("patch"), by_path)
        elif action == "undo":
            _undo_patch(data, body.get("undo") if isinstance(body.get("undo"), dict) else {}, by_path)
        else:
            raise ArcsError("Unknown action")
        _save(root, data)
    return {**get_arcs(root), **extra}


# ── the agent ───────────────────────────────────────────────────────────────


def job_status(root: Path) -> dict[str, Any] | None:
    with _guard:
        job = _jobs.get(str(Path(root).resolve()))
        if not job:
            return None
        return {k: list(v) if isinstance(v, list) else v for k, v in job.items() if k != "holders"}


def stop_run(root: Path) -> None:
    with _guard:
        job = _jobs.get(str(Path(root).resolve()))
        if not job or not job["active"]:
            return
        job["stopped"] = True
        holders = list(job["holders"])
    for holder in holders:
        holder.cancelled = True
        if callable(holder.interrupt):
            holder.interrupt()
        holder.done.set()


def _chosen(body: dict[str, Any]) -> dict[str, str] | None:
    chosen = body.get("using")
    if chosen is None:
        return None
    from .discuss import DISCUSS_AGENTS, ContextError, normalized_model_selection
    if not isinstance(chosen, dict) or chosen.get("agent") not in DISCUSS_AGENTS:
        raise ArcsError("Choose Claude, Codex or Agy")
    try:
        return {"agent": chosen["agent"], **normalized_model_selection(chosen)}
    except ContextError as exc:
        raise ArcsError(str(exc)) from exc


def _asker(root: Path, manager: Any, using: dict[str, str], job: dict[str, Any]):
    if manager is None or not hasattr(manager, "_client_for"):
        raise ArcsError("No agent is available to read the scenes.")

    def ask(prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        for last in (False, True):
            try:
                return links._parse_json(links._ask_agent(root, manager, using, prompt, schema, job))
            except ValueError:
                if last:
                    raise
        raise AssertionError
    return ask


def suggest_ends(root: Path, body: dict[str, Any], manager: Any) -> dict[str, Any]:
    """Names for the two ends of a line the writer described in their own words."""
    label = _clean(body.get("label"), LABEL_MAX)
    if not label:
        raise ArcsError("Say in one line what goes up and down")
    who = " and ".join(x for x in (_clean(body.get("a"), NAME_MAX), _clean(body.get("b"), NAME_MAX)) if x) or "a character"
    cfg = Config.load(root)
    with _guard:
        using = _chosen(body) or _using(cfg, _load(root))
    job = {"stopped": False, "holders": set()}
    answer = _asker(root, manager, using, job)(ENDS_PROMPT.format(label=label.replace('"', "'"), who=who), ENDS_SCHEMA)
    shape = str(answer.get("shape") or "one")
    return {"ok": True, "lo": _clean(answer.get("lo"), END_MAX), "hi": _clean(answer.get("hi"), END_MAX),
            "shape": "each" if shape == "each" and body.get("b") else "one"}


def start_run(root: Path, body: dict[str, Any], manager: Any) -> dict[str, Any]:
    """Rate the arc's new and changed scenes, then find what leads up to each turn."""
    cfg = Config.load(root)
    chosen = _chosen(body)
    key = str(Path(root).resolve())
    with _guard:
        data = _load(root)
        arc = _find(data, body.get("id"))
        job = _jobs.get(key)
        if job and job["active"]:
            raise ArcsError("An arc is already being read.")
        if chosen and chosen != data["using"]:
            data["using"] = chosen
            _save(root, data)
        using = _using(cfg, data)
        job = {"active": True, "arc": arc["id"], "stage": "read", "done": 0, "total": 0, "found": 0, "failed": 0,
               "error": "", "stopped": False, "using": using, "doing": [], "recent": [], "holders": set()}
        ask = _asker(root, manager, using, job)
        _jobs[key] = job
    threading.Thread(target=_run, args=(Path(root), cfg, arc["id"], ask, job), daemon=True, name="arcs").start()
    return get_arcs(root)


def _run(root: Path, cfg: Config, arc_id: str, ask: Any, job: dict[str, Any]) -> None:
    try:
        _read_arc(root, cfg, arc_id, ask, job)
    except links._Stopped:
        pass
    except Exception as exc:  # noqa: BLE001 - shown to the writer
        with _guard:
            job["error"] = str(exc)[:300]
    finally:
        with _guard:
            job["active"] = False


def _who(arc: dict[str, Any]) -> str:
    return f"{arc['a']} and {arc['b']}" if arc.get("b") else arc["a"]


def _measure_text(arc: dict[str, Any]) -> str:
    guide = MEASURES.get(arc["measure"], {}).get("guide") or ""
    return arc["label"] + (f". {guide}" if guide else "")


def _judge(arc: dict[str, Any], turn: dict[str, Any], earlier: list[_Place], found: list[dict[str, Any]],
           texts: dict[str, links._Scene], order: dict[str, int], ask: Any, root: Path) -> dict[str, str]:
    """Whether the turn is earned, judged by the agent from its scene, every
    lead-up (with the words around it) and how far back each one sits."""
    scene = texts[turn["path"]]
    near = {p.path for p in earlier[-NEAR:]}
    # A link the writer dismissed from this turn is not evidence for it.
    items = [dict(x) for x in found] + [x for x in _links_into(root, turn["path"])
                                        if x["from"]["path"] in texts and x["id"] not in arc["dismissed"]]
    rows = []
    for n, x in enumerate(items, 1):
        src = texts[x["from"]["path"]]
        when = "just before the turn" if x["from"]["path"] in near else "well before the turn"
        rows.append(f"{n}. {x.get('what') or 'lead-up'} ({src.title}, {when}): {links._around(src.text, x['from']['quote'], 300)}")
    outline = "\n".join(f"- {p.title}" + (" (just before)" if p.path in near else "") for p in earlier)
    prompt = (VERDICT_PROMPT.format(turn=turn["name"], scene=scene.title, who=_who(arc), measure=arc["label"], near=NEAR)
              + f"\nTHE SHARED SCENES BEFORE IT, IN ORDER:\n{outline or '(none)'}"
              + f"\n\nWHAT AN EARLIER READ FOUND LEADING UP TO IT (judge these yourself; they may be weak):\n" + ("\n".join(rows) or "(nothing)")
              + f"\n\nTHE TURN'S SCENE ({scene.note}):\n{scene.text}")
    answer = ask(prompt, VERDICT_SCHEMA)
    verdict = str(answer.get("verdict") or "").strip().lower()
    if verdict not in VERDICTS:
        return {}
    return {"verdict": verdict, "who": _clean(answer.get("who"), NAME_MAX), "reason": _clean(answer.get("reason"), REASON_MAX),
            "missing": _clean(answer.get("missing"), REASON_MAX), "hash": scene.hash}


def _read_arc(root: Path, cfg: Config, arc_id: str, ask: Any, job: dict[str, Any]) -> None:
    with _guard:
        arc = _find(_load(root), arc_id)
    places = _places(root, cfg)
    order = {p.path: p.index for p in places}
    texts = links._read_scenes(root, cfg)
    sig = _signature(arc)
    shared = [(p, presence) for p, presence in _shared(arc, places)
              if p.path in texts and texts[p.path].word_count >= links.MIN_WORDS]
    todo = [p for p, _ in shared if not _is_rated(arc, p.path, texts, sig)]
    extra = {"two": "\n50 means even.", "each": f"\nvalue is {arc['a']}'s side; value_b is {arc.get('b')}'s side, rated separately."}.get(arc["shape"], "")

    def rate(place: _Place) -> None:
        scene = texts[place.path]
        # value_b is asked for even on a single line, where it is ignored: the
        # answer format needs every field listed (RATE_SCHEMA).
        prompt = RATE_PROMPT.format(who=_who(arc), measure=_measure_text(arc), lo=arc["lo"], hi=arc["hi"], extra=extra,
                                    value_b='"value_b":0,', note=scene.note) + scene.text
        answer = ask(prompt, RATE_SCHEMA)
        value = answer.get("value")
        if not links.is_whole(value):
            raise ValueError("The agent gave no value.")
        quote = _clean(answer.get("quote"), QUOTE_MAX)
        confidence = answer.get("confidence") if links.is_whole(answer.get("confidence")) else 50
        if scene.find(quote) is None:
            # A rating without its words cannot be checked; keep it, less sure.
            quote, confidence = "", min(confidence, 40)
        entry = {"hash": scene.hash, "sig": sig, "value": max(0, min(100, value)), "confidence": max(0, min(100, confidence)),
                 "reason": _clean(answer.get("reason"), REASON_MAX), "quote": quote, "source": "agent"}
        if arc["shape"] == "each" and links.is_whole(answer.get("value_b")):
            entry["value_b"] = max(0, min(100, answer["value_b"]))
        with _guard:
            fresh = _load(root)
            target = next((x for x in fresh["arcs"] if x["id"] == arc_id), None)
            if target is None or _signature(target) != sig:
                raise links._Stopped()
            if (target["scenes"].get(place.path) or {}).get("source") != "writer":
                target["scenes"][place.path] = entry
            _save(root, fresh)
            job["recent"] = [*job["recent"], f"{place.title}, {entry['value']}"][-3:]

    links._each(job, "read", todo, rate, lambda p: f"Reading {p.title}")

    with _guard:
        arc = _find(_load(root), arc_id)
    turns = [t for t in arc["turns"] if t.get("path") in texts and not _leadups_fresh(arc, t["path"], texts)]

    def leadups(turn: dict[str, Any]) -> None:
        at = order[turn["path"]]
        earlier = [p for p, _ in shared if order[p.path] < at][-LEADUP_SCENES:]
        if not earlier:
            found: list[dict[str, Any]] = []
        else:
            scene = texts[turn["path"]]
            parts = [LEADUP_PROMPT.format(who=_who(arc), turn=turn["name"], measure=arc["label"])]
            for n, p in enumerate(earlier, 1):
                words = texts[p.path].text.split()
                parts.append(f"\nEARLIER SCENE {n} ({texts[p.path].note}):\n" + " ".join(words[:LEADUP_WORDS]))
            parts.append(f"\nTHE TURN'S SCENE ({scene.note}):\n{scene.text}")
            answer = ask("\n".join(parts), LEADUP_SCHEMA)
            found = []
            for row in links._dicts(answer.get("leadups")):
                n = row.get("scene")
                if not links.is_whole(n) or not 0 < n <= len(earlier):
                    continue
                source = texts[earlier[n - 1].path]
                fq, tq = _clean(row.get("from_quote"), QUOTE_MAX), _clean(row.get("to_quote"), QUOTE_MAX)
                if source.find(fq) is None or scene.find(tq) is None:
                    continue
                conf = row.get("confidence") if links.is_whole(row.get("confidence")) else 50
                found.append({"id": uuid.uuid4().hex[:10], "from": {"path": source.path, "quote": fq},
                              "to": {"path": scene.path, "quote": tq},
                              "kind": "echo" if str(row.get("kind")).strip().lower() == "echo" else "lead-up",
                              "confidence": max(0, min(100, conf)), "what": _clean(row.get("what"), LABEL_MAX),
                              "reason": _clean(row.get("reason"), REASON_MAX), "source": "agent"})
        verdict = _judge(arc, turn, earlier, found, texts, order, ask, root)
        with _guard:
            fresh = _load(root)
            target = next((x for x in fresh["arcs"] if x["id"] == arc_id), None)
            if target is None:
                raise links._Stopped()
            target["leadups"][turn["path"]] = found
            target.setdefault("verdicts", {})[turn["path"]] = verdict
            target.setdefault("leadup_marks", {})[turn["path"]] = texts[turn["path"]].hash
            _save(root, fresh)
            job["found"] += len(found)

    links._each(job, "leadups", turns, leadups, lambda t: f"Checking what leads up to “{t['name']}”")
    with _guard:
        fresh = _load(root)
        target = next((x for x in fresh["arcs"] if x["id"] == arc_id), None)
        if target is not None:
            target["updated_at"] = _now()
            _save(root, fresh)
