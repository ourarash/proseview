"""Arcs: one relationship or one character, followed across the scenes they share.

The writer picks who an arc follows and what its line measures (closeness by
default, or trust, power, or a measure in their own words with two named
ends). An agent reads each shared scene and rates it on that line, with one
reason and a quote checked against the text.

Everything lives in ``.proseview/arcs.json``. A scene is read again only when
its text or the arc's line changes. A value the writer sets by hand is kept.
Turns, lead-ups and verdicts saved by earlier versions stay in the file
untouched, but nothing reads or shows them.
"""

from __future__ import annotations

import hashlib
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
REASON_MAX = 400
MOMENT_MAX = 80
QUOTE_MAX = 400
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
    # Not a line: what they fear and want, in words, drawn as a timeline.
    "motive": {"name": "Fear and desire", "lo": "fear", "hi": "desire", "shape": "one", "pair": "", "kind": "words",
               "guide": "What each one fears and wants in each scene, in a few words, with the line that shows it. "
                        "Drawn as a timeline that marks where it changes, and leaves a gap where nothing on the page shows it."},
    "custom": {"name": "Your own", "lo": "", "hi": "", "shape": "one", "pair": "",
               "guide": ""},
}

#: The rows of a Fear and desire arc: what is read for each character.
LANES = ("desire", "fear")
LANE_MAX = 90
RUN_LABEL_MAX = 60

MOTIVE_PROMPT = """You are reading one scene of a novel for its author, who is tracking what drives {who} across the book.
For {each}, say what they fear and what they want in this scene, as it shows on the page.
Write each as a short phrase under 10 words, in plain words, without names of scenes, like "Being made a fool of again" or "To look like he belongs in her world".
Name the underlying fear or want, the same words you would use in another scene where it has not changed, not the event.
Leave a phrase empty ("") when nothing on the page in this scene shows it. Do not guess from other scenes.
Each quote: the words that show it, copied exactly from the scene, one unbroken passage under 25 words; "" when the phrase is empty.
Return only JSON: {shape}

SCENE ({note}):
"""

RUNS_PROMPT = """A novelist is tracking what {who} {verb} across the book. Here it is, scene by scene, in story order:
{rows}
Group neighbouring scenes where it is essentially the same {noun} into runs, and start a new run where it changes.
A scene marked (nothing) is never part of a run. Give each run a label under 8 words in plain words.
Return only JSON: {{"runs":[{{"from":1,"to":3,"label":"..."}}]}}
"""
RUNS_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["runs"],
               "properties": {"runs": {"type": "array", "items": {
                   "type": "object", "additionalProperties": False, "required": ["from", "to", "label"],
                   "properties": {"from": {"type": "integer"}, "to": {"type": "integer"}, "label": {"type": "string"}}}}}}


def _words(arc: dict[str, Any]) -> bool:
    return MEASURES.get(arc.get("measure", ""), {}).get("kind") == "words"


def _lane_keys(arc: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(key, who, lane) for each row a Fear and desire arc reads: desire and fear for a, then for b."""
    keys = [(lane, arc["a"], lane) for lane in LANES]
    if arc.get("b"):
        keys += [(lane + "_b", arc["b"], lane) for lane in LANES]
    return keys


def _motive_schema(arc: dict[str, Any]) -> dict[str, Any]:
    props = {}
    for key, _, _ in _lane_keys(arc):
        props[key] = {"type": "string"}
        props[key + "_quote"] = {"type": "string"}
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}

RATE_PROMPT = """You are reading one scene of a novel for its author. Rate the scene on one line that follows {who} across the book.
The line measures: {measure}
Bottom of the line (0): {lo}. Top of the line (100): {hi}.{extra}
Rate only what this scene shows on the page, not what you expect later. Use the whole range: most scenes are not at either end.
confidence, 0 to 100: how plainly the scene shows it. Low when one of them is offstage or the scene barely touches the line.
reason: one plain sentence for the writer, under 30 words, naming the people and what happens. Do not mention scores or the line.
moment: what happens between them in this scene and where, under 12 words, like "At the festival, they trade 'I love you'". No scene title.
quote: the words the rating rests on, copied exactly from the scene, one unbroken passage under 25 words.
Return only JSON: {{"value":0,{value_b}"confidence":0,"moment":"...","reason":"...","quote":"..."}}

SCENE ({note}):
"""

ENDS_PROMPT = """A novelist wants a line across their book that measures: "{label}". It follows {who}, scene by scene.
Suggest names for the two ends of that line and its shape.
lo: the bottom end, under 6 words. hi: the top end, under 6 words.
shape: "one" for a single line; "each" when the two people should each get their own line because they can feel differently.
Return only JSON: {{"lo":"...","hi":"...","shape":"one"}}
"""

RATE_SCHEMA = {"type": "object", "additionalProperties": False,
               "required": ["value", "value_b", "confidence", "moment", "reason", "quote"],
               "properties": {"value": {"type": "integer"}, "value_b": {"type": "integer"}, "confidence": {"type": "integer"},
                              "moment": {"type": "string"}, "reason": {"type": "string"}, "quote": {"type": "string"}}}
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
        # Hand-set values live here, so never write over an unreadable file.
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
           "shape": shape, "created": _now(), "scenes": {}}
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
    if "words" in entry:
        view["words"] = {}
        for key, item in entry["words"].items():
            line = scene.find(item.get("quote", "")) if scene is not None and item.get("quote") else None
            view["words"][key] = {**item, "line": line}
        view["stale"] = scene is not None and entry.get("hash") != scene.hash
    if "value" in entry:
        view.update({k: entry[k] for k in ("value", "value_b", "confidence", "moment", "reason", "quote", "source") if k in entry})
        view["stale"] = scene is not None and entry.get("hash") != scene.hash
        view["line"] = scene.find(entry.get("quote", "")) if scene is not None and entry.get("quote") else None
    return view


def get_arcs(root: Path) -> dict[str, Any]:
    # Reads the scenes and the saved Links afresh each time, on purpose: a book
    # of 65 scenes takes under 30 ms, and nothing cached can go stale.
    cfg = Config.load(root)
    with _guard:
        job = job_status(root)
        data = _load(root)
    places = _places(root, cfg)
    texts = links._read_scenes(root, cfg)
    arcs = []
    for arc in data["arcs"]:
        shared = _shared(arc, places)
        sig = _signature(arc)
        scenes = [_scene_view(p, presence, arc["scenes"].get(p.path), texts.get(p.path)) for p, presence in shared]
        pending = [s["path"] for s in scenes if not s["sketch"] and not _is_rated(arc, s["path"], texts, sig)]
        item = {**{k: arc[k] for k in ("id", "a", "b", "measure", "label", "lo", "hi", "shape", "created")},
                "name": _name(arc), "scenes": scenes, "pending": pending, "kind": "words" if _words(arc) else "line"}
        if _words(arc):
            item["lanes"] = [{"key": key, "who": who, "lane": lane, "runs": _runs_view(arc, key, scenes)} for key, who, lane in _lane_keys(arc)]
        arcs.append(item)
    return {"ok": True, "arcs": arcs, "suggestions": suggestions(places, data["arcs"]), "cast": cast(places),
            "measures": [{"id": k, **{x: v[x] for x in ("name", "lo", "hi", "shape", "guide")}, "pair": bool(v["pair"]), "kind": v.get("kind", "line")}
                         for k, v in MEASURES.items()],
            "using": _using(cfg, data), "job": job}


def _is_rated(arc: dict[str, Any], path: str, texts: dict[str, links._Scene], sig: str) -> bool:
    entry = arc["scenes"].get(path) or {}
    if entry.get("source") == "writer":
        return True
    scene = texts.get(path)
    # A rating from before key moments were asked for is read again on the next Update.
    done = "words" in entry if _words(arc) else "moment" in entry
    return bool(scene) and entry.get("hash") == scene.hash and entry.get("sig") == sig and done


def _lane_rows(arc: dict[str, Any], key: str, paths: list[str]) -> list[str]:
    """What each scene says for one row, in story order; "" where nothing shows it."""
    return [((arc["scenes"].get(p) or {}).get("words") or {}).get(key, {}).get("text", "") for p in paths]


def _runs_sig(rows: list[str]) -> str:
    return hashlib.sha1("\n".join(rows).encode("utf-8")).hexdigest()[:16]


def _runs_view(arc: dict[str, Any], key: str, scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Runs of neighbouring scenes that say the same thing, by path. A saved
    grouping is used while its rows are unchanged; otherwise each scene with
    words is its own run, until the next Update groups them."""
    read = [s["path"] for s in scenes if "words" in s]
    rows = _lane_rows(arc, key, read)
    saved = (arc.get("runs") or {}).get(key) or {}
    if saved.get("sig") == _runs_sig(rows) and saved.get("runs"):
        return [r for r in saved["runs"] if r.get("from") in read and r.get("to") in read]
    return [{"from": p, "to": p, "label": t} for p, t in zip(read, rows) if t]


def _using(cfg: Config, data: dict[str, Any]) -> dict[str, str]:
    return data["using"] or {"agent": cfg.beatmap.agent or "claude", "model": cfg.beatmap.model, "effort": ""}


def read_scene(root: Path, arc_id: str, path: str, quote: str | None = None) -> dict[str, Any]:
    """One scene of an arc, paragraph by paragraph, with the words its value rests on marked.

    An arc copied into a plan passes its own quote, since the arc may since have changed or gone."""
    if quote is None:
        arc = _find(_load(root), arc_id)
        quote = (arc["scenes"].get(path) or {}).get("quote") or ""
    texts = links._read_scenes(root, Config.load(root))
    if path not in texts:
        raise ArcsError("That scene is gone. Reload to see the current ones.")
    return {"ok": True, "path": path, "paragraphs": links._marked(texts[path].text, quote)}


# ── editing ─────────────────────────────────────────────────────────────────

#: What every chat is told, so it can read the arcs, propose changes and try a what if.
CHAT_NOTE = (
    "Arcs: the writer's arcs are in .proseview/arcs.json, when it exists (git-ignored; read it directly). Each arc in "
    "\"arcs\" has \"id\", \"a\" and \"b\" (who it follows; b is empty for one character), \"label\" (what the line "
    "measures), \"lo\" and \"hi\" (the names of its two ends, 0 and 100), \"shape\" (\"one\", or \"each\": value is a's "
    "and value_b is b's) and \"scenes\" (scene path to the agent's \"value\", \"confidence\", \"reason\" and \"quote\"). "
    "Ignore any \"turns\", \"leadups\" or \"verdicts\" in it: they are no longer used. "
    "When the writer asks to change where a scene sits on an arc, never edit that file: output one "
    "```proseview:arcs-patch block: {\"arc\": \"id\", \"values\": [{\"path\": \"...\", \"value\": 40, \"reason\": \"...\"}]}. "
    "It shows as a card, and nothing changes until the writer clicks Apply. "
    "When the writer asks \"what if\" about a change to the story, read the scenes involved, answer in a sentence or two, "
    "then output one ```proseview:arc-whatif block: {\"arc\": \"id\", \"title\": \"What if ...\", \"verdict\": an optional "
    "two-word result, \"facts\": [{\"k\": \"Touches\", \"v\": \"...\"}], \"points\": [{\"path\": \"existing scene path\", "
    "\"value\": 60} or {\"after\": \"scene path\", \"title\": \"new beat\", \"value\": 68}], \"leadups\": [{\"from\": "
    "{\"path\": \"...\", \"quote\": \"exact words\"} or {\"draft\": \"a new line you propose\", \"after\": \"scene path\"}, "
    "\"to\": {\"path\": \"...\", \"quote\": \"exact words\"} or {\"draft\": \"...\", \"replaces\": \"exact words it replaces\"}, "
    "\"what\": \"...\", \"reason\": \"...\"}] for the moments the change connects, and \"plan\": \"markdown for a plan: the "
    "result and - [ ] checklist items\"}. Draft lines are yours and must be marked as drafts; every quote must be exact "
    "words from the scene. The card can show the change on the arc and add it to a plan. Never edit scenes for a what if."
)
PATCH_MAX = 60


def _apply_patch(data: dict[str, Any], patch: Any, places: dict[str, _Place]) -> dict[str, Any]:
    patch = patch if isinstance(patch, dict) else {}
    arc = _find(data, patch.get("arc"))
    # One change for each scene, the last one given, so an undo has one to take back.
    values = list({str(x.get("path")): x for x in patch.get("values") or [] if isinstance(x, dict)}.values())
    if not 0 < len(values) <= PATCH_MAX:
        raise ArcsError(f"Send between 1 and {PATCH_MAX} changes")
    back: dict[str, Any] = {"arc": arc["id"], "values": []}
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
    return {k: v for k, v in back.items() if v}


def _undo_patch(data: dict[str, Any], back: dict[str, Any]) -> None:
    arc = _find(data, back.get("arc"))
    for v in back.get("values") or []:
        if v.get("restore"):
            arc["scenes"][v["path"]] = v["restore"]
        else:
            arc["scenes"].pop(v["path"], None)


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
        elif action == "patch":
            extra["undo"] = _apply_patch(data, body.get("patch"), by_path)
        elif action == "undo":
            _undo_patch(data, body.get("undo") if isinstance(body.get("undo"), dict) else {})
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


def _read_arc(root: Path, cfg: Config, arc_id: str, ask: Any, job: dict[str, Any]) -> None:
    with _guard:
        arc = _find(_load(root), arc_id)
    places = _places(root, cfg)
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
                 "moment": _clean(answer.get("moment"), MOMENT_MAX), "reason": _clean(answer.get("reason"), REASON_MAX), "quote": quote, "source": "agent"}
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

    if _words(arc):
        _read_words(root, arc, arc_id, sig, todo, texts, shared, ask, job)
        return
    links._each(job, "read", todo, rate, lambda p: f"Reading {p.title}")

    with _guard:
        fresh = _load(root)
        target = next((x for x in fresh["arcs"] if x["id"] == arc_id), None)
        if target is not None:
            target["updated_at"] = _now()
            _save(root, fresh)


def _read_words(root: Path, arc: dict[str, Any], arc_id: str, sig: str, todo: list[_Place],
                texts: dict[str, links._Scene], shared: list[tuple[_Place, str]], ask: Any, job: dict[str, Any]) -> None:
    """Read a Fear and desire arc: words and a quote per row for each scene, then group neighbouring scenes into runs."""
    keys = _lane_keys(arc)
    each = " and ".join(sorted({who for _, who, _ in keys}, key=[k[1] for k in keys].index))
    shape = "{" + ",".join(f'"{k}":"...","{k}_quote":"..."' for k, _, _ in keys) + "}"
    legend = "; ".join(f'{k} is what {who} {"fears" if lane == "fear" else "wants"}' for k, who, lane in keys)
    schema = _motive_schema(arc)

    def read(place: _Place) -> None:
        scene = texts[place.path]
        prompt = MOTIVE_PROMPT.format(who=_who(arc), each=each, shape=shape, note=scene.note).replace(
            "Return only JSON:", legend + ".\nReturn only JSON:") + scene.text
        answer = ask(prompt, schema)
        words = {}
        for key, _, _ in keys:
            text = _clean(answer.get(key), LANE_MAX)
            quote = _clean(answer.get(key + "_quote"), QUOTE_MAX)
            if text:
                words[key] = {"text": text, "quote": quote if quote and scene.find(quote) is not None else ""}
        entry = {"hash": scene.hash, "sig": sig, "words": words, "source": "agent"}
        with _guard:
            fresh = _load(root)
            target = next((x for x in fresh["arcs"] if x["id"] == arc_id), None)
            if target is None or _signature(target) != sig:
                raise links._Stopped()
            target["scenes"][place.path] = entry
            _save(root, fresh)
            shown = words.get(keys[0][0], {}).get("text") or "nothing on the page"
            job["recent"] = [*job["recent"], f"{place.title}: {shown}"][-3:]

    links._each(job, "read", todo, read, lambda p: f"Reading {p.title}")

    # Then one short ask per row turns the scene-by-scene words into runs.
    with _guard:
        fresh = _load(root)
        target = next((x for x in fresh["arcs"] if x["id"] == arc_id), None)
    if target is None:
        return
    paths = [p.path for p, _ in shared if "words" in (target["scenes"].get(p.path) or {})]
    runs: dict[str, Any] = {}
    for key, who, lane in keys:
        rows = _lane_rows(target, key, paths)
        saved = (target.get("runs") or {}).get(key) or {}
        if saved.get("sig") == _runs_sig(rows) or not any(rows):
            runs[key] = saved if saved.get("sig") == _runs_sig(rows) else {"sig": _runs_sig(rows), "runs": []}
            continue
        if job.get("stopped"):
            raise links._Stopped()
        listing = "\n".join(f"{n}. {t or '(nothing)'}" for n, t in enumerate(rows, 1))
        try:
            answer = ask(RUNS_PROMPT.format(who=who, verb="fears" if lane == "fear" else "wants", noun=lane, rows=listing), RUNS_SCHEMA)
            grouped = _clean_runs(answer.get("runs"), rows, paths)
        except Exception:  # noqa: BLE001 - one scene per run still shows everything
            grouped = None
        runs[key] = {"sig": _runs_sig(rows), "runs": grouped or [{"from": p, "to": p, "label": t} for p, t in zip(paths, rows) if t]}
    with _guard:
        fresh = _load(root)
        target = next((x for x in fresh["arcs"] if x["id"] == arc_id), None)
        if target is not None and _signature(target) == sig:
            target["runs"] = runs
            target["updated_at"] = _now()
            _save(root, fresh)


def _clean_runs(found: Any, rows: list[str], paths: list[str]) -> list[dict[str, Any]] | None:
    """Runs as paths, in order and apart, each over scenes that all have words; None if the answer will not do."""
    if not isinstance(found, list):
        return None
    out, last = [], 0
    for run in found:
        if not isinstance(run, dict) or not links.is_whole(run.get("from")) or not links.is_whole(run.get("to")):
            return None
        a, b = run["from"], run["to"]
        if a < 1 or b < a or b > len(rows) or a <= last or not all(rows[i] for i in range(a - 1, b)):
            return None
        label = _clean(run.get("label"), RUN_LABEL_MAX) or rows[a - 1]
        out.append({"from": paths[a - 1], "to": paths[b - 1], "label": label})
        last = b
    covered = {i for r in found for i in range(r["from"], r["to"] + 1)}
    if any(t and (n + 1) not in covered for n, t in enumerate(rows)):
        return None
    return out


# --- Copy to plan -----------------------------------------------------------
# A plan gets the arc as it is now, written into its description: a Mermaid
# line chart and a table whose numbers match the chart's axis. It is plain
# Markdown saved in git with the plan, so changing or deleting the arc later
# cannot break it.

def _cell(text: Any) -> str:
    return " ".join(str(text or "").split()).replace("|", "\\|")


#: The fenced block a plan holds an arc's chart in.
ARC_BLOCK = "proseview:arc"


def arc_section(root: Path, arc_id: str, today: str | None = None) -> str:
    """The arc as a section for a plan. Raises if the arc is gone or unread."""
    view = next((a for a in get_arcs(root)["arcs"] if a["id"] == arc_id), None)
    if view is None:
        raise ArcsError("That arc no longer exists.")
    words = view.get("kind") == "words"
    rated = [sc for sc in view["scenes"] if ("words" in sc if words else "value" in sc)]
    if not rated:
        raise ArcsError("No scene on this arc has been read yet. Update it first.")
    cfg = Config.load(root)
    prefix = resolve_manuscript_dir(Path(root), cfg.manuscript_subdir).relative_to(Path(root).resolve()).as_posix()
    title = f"{view['name']} · {view['label']}"
    day = today or datetime.now().astimezone().date().isoformat()
    each = view["shape"] == "each" and any("value_b" in sc for sc in rated)
    # Proseview draws this block as the Arcs chart itself: the same line, dots,
    # tooltips and scene cards. It is a copy, so the plan keeps it when the arc
    # changes or is deleted; other apps show it as code and still have the table.
    keep = ("path", "title", "value", "value_b", "moment", "reason", "quote", "line", "source", "presence", "confidence")
    snapshot = {"v": 1, "id": view["id"], "name": view["name"], "label": view["label"], "lo": view["lo"], "hi": view["hi"],
                "shape": view["shape"] if each else "one", "measure": view.get("measure", ""), "copied": day,
                "scenes": [{k: sc[k] for k in keep if sc.get(k) not in (None, "")} for sc in rated]}
    if words:
        snapshot["kind"] = "words"
        snapshot["lanes"] = view["lanes"]
        for out, sc in zip(snapshot["scenes"], rated):
            out["words"] = sc["words"]
    chart = ["```" + ARC_BLOCK, json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), "```"]
    if words:
        return _words_section(view, rated, chart, title, day, prefix)
    lines = [f"## Arc: {title}", "",
             f"Copied from Arcs on {day}. 0 is \u201c{view['lo']}\u201d and 100 is \u201c{view['hi']}\u201d. "
             "Values are the agent\u2019s reading of each scene, unless marked as set by you."
             + (f" The second line is {view['b']}." if each else ""), "",
             *chart, "",
             "| # | Scene | Value | Key moment |", "|---|---|---|---|"]
    for n, sc in enumerate(rated, 1):
        chapter = str(sc.get("chapter") or "")
        place = (chapter if not chapter or chapter.lower().startswith("ch") else f"Ch {chapter}") + (f" · {sc['number']}" if sc.get("number") else "")
        path = sc["path"] if prefix == "." else f"{prefix}/{sc['path']}"
        value = str(sc["value"]) + (f" / {sc['value_b']}" if each and "value_b" in sc else "")
        if sc.get("source") == "writer":
            value += " (set by you)"
        name = f"[{_cell(sc['title'])}](<{path}>)" + (f" ({_cell(place)})" if place else "")
        lines.append(f"| {n} | {name} | {value} | {_cell(sc.get('moment') or sc.get('reason'))} |")
    return "\n".join(lines) + "\n"


def _scene_cell(sc: dict[str, Any], prefix: str) -> str:
    chapter = str(sc.get("chapter") or "")
    place = (chapter if not chapter or chapter.lower().startswith("ch") else f"Ch {chapter}") + (f" · {sc['number']}" if sc.get("number") else "")
    path = sc["path"] if prefix == "." else f"{prefix}/{sc['path']}"
    return f"[{_cell(sc['title'])}](<{path}>)" + (f" ({_cell(place)})" if place else "")


def _words_section(view: dict[str, Any], rated: list[dict[str, Any]], chart: list[str], title: str, day: str, prefix: str) -> str:
    """A Fear and desire arc for a plan: its timeline, then a table of what each scene shows."""
    lanes = view["lanes"]
    heads = [f"{_cell(l['who'])}: {'fears' if l['lane'] == 'fear' else 'wants'}" for l in lanes]
    lines = [f"## Arc: {title}", "",
             f"Copied from Arcs on {day}. The agent’s reading of what each one fears and wants, scene by scene. "
             "An empty cell means nothing on the page shows it.", "",
             *chart, "",
             "| # | Scene | " + " | ".join(heads) + " |", "|---|---|" + "---|" * len(lanes)]
    for n, sc in enumerate(rated, 1):
        cells = [_cell((sc["words"].get(l["key"]) or {}).get("text", "")) for l in lanes]
        lines.append(f"| {n} | {_scene_cell(sc, prefix)} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def copy_to_plan(root: Path, body: dict[str, Any]) -> dict[str, Any]:
    """Add the arc to a plan as a comment, or start a plan with it as its first comment.

    The plan's description is the writer's and is never changed."""
    from . import plans
    section = arc_section(root, str(body.get("arc") or ""))
    if body.get("number"):
        number = body["number"]
    else:
        number = plans.create_plan(root, {"title": str(body.get("title") or "").strip(),
                                          "scenes": [s for s in (body.get("scenes") or []) if isinstance(s, str)][:40]})["number"]
    plan = plans.add_comment(root, {"number": number, "text": section})
    comment = plan["comments"][-1]["n"] if plan.get("comments") else None
    return {"ok": True, "plan": {**{k: plan[k] for k in ("number", "title", "path")}, "comment": comment}}
