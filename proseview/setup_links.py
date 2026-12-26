"""Setups and payoffs across scenes: the Links view on the Timeline's book map.

A beat map reads one scene, so it cannot know which small detail comes back
later. This runs three steps over the book instead:

1. Each scene gets two short lists: what could return later, and what seems to
   come from earlier. They are saved with the scene's hash, so an unchanged
   scene is never read again.
2. The lists are matched across scenes, a group of scenes at a time.
3. Each match is checked by re-reading both scenes. A link stays only when an
   exact quote from each scene shows it.

Everything lives in ``.proseview/setup_links.json``. Links the writer adds by
hand are kept through every run, and links they dismiss do not come back.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .beatmap import compute_scene_hash
from .config import Config
from .lexical import prose_only
from .repo import atomic_write_text, read_repo_text
from .scenes import extract_scene_text, iter_scene_paths, resolve_manuscript_dir, split_frontmatter

SCHEMA_VERSION = 1
#: Shorter scenes are outlines; there is no prose to quote yet.
MIN_WORDS = 80
#: Scenes matched against the rest of the book in one request.
MATCH_GROUP = 8
WORKERS = 4
RATE_GROUP = 25
#: Links rated below this are true but not worth the writer's time.
USEFUL = 50
#: Raised when scenes should be read again because LIST_PROMPT looks for more.
LIST_VERSION = 2
REASON_MAX = 400
REQUEST_TIMEOUT = 300.0
LABEL_MAX = 160
QUOTE_MAX = 400

LIST_PROMPT = """Read this one scene from a book. You cannot see the other scenes.
Return only JSON: {"could_return":[{"item":"...","quote":"..."}],"from_earlier":[{"item":"...","quote":"..."}]}
could_return: up to 14 concrete things a later scene could use: an object, access or a skill gained, a lie or secret, a promise, an unanswered question, a repeated phrase or habit, a striking line, image or gesture, a debt, a physical detail given odd attention. Skip mood and general theme.
from_earlier: up to 12 things this scene treats as already known, repeats, or pays off.
item: under 14 words. quote: copied exactly from the scene, under 20 words.

SCENE:
"""

MATCH_PROMPT = """Below are lists made from separate scenes of one book. Each scene was read alone. Find links between DIFFERENT scenes where one sets up something specific that the other uses, repeats, reveals or pays off.
At least one end of every link must be a FOCUS scene. Go through every focus item and look for its partner.
Link only the same specific thing, not a shared theme, character or place. Page order can differ from story order. Up to 40 links.
Return only JSON: {"links":[{"a":"id","b":"id","what":"under 10 words"}]}
"""

CHECK_PROMPT = """Two scenes from one book, and proposed links between them. Decide which links are real.
Real means one scene sets up a specific thing (object, access, fact, line, promise, lie, plan, habit) that the other scene uses, repeats, reveals, answers or pays off. A shared theme, a general cause or a link you have to argue for is not enough.
Judge every link by itself: do not reject one for resembling another. Where the later scene has a stronger moment for the same link (a lie confessed rather than only questioned), quote that one.
Return only JSON: {"links":[{"n":1,"real":true,"what":"under 8 words, plain","first":"A or B","quote_a":"...","quote_b":"..."}]}
first: the scene that comes first in the story, which holds the setup. Page order can differ from story order; use the scene notes and the text.
quote_a, quote_b: exact text from that scene, one unbroken passage under 20 words, each showing the thing by itself. If either scene has no such quote, real is false.
"""

RATE_PROMPT = """Below are links found between scenes of one novel. Each has an earlier passage and the later passage it is linked to; the linked words are inside >> <<, with some of the text around them. Most are true, but many are not worth a novelist's time. Judge each one.
kind: "setup" when the first passage plants something that the later one uses, reveals, breaks or answers. "echo" when a line, image or gesture comes back later with a new meaning, even if nothing in the plot depends on it.
confidence, 0 to 100: how sure you are that this is a deliberate link the writer would want to know about. First pick the band, then a number inside it: near the top when it plainly fits, near the bottom when it barely does.
80 to 100: a real plant and payoff. Something specific is set down, and later it comes back changed: used, revealed, broken or answered. If the writer cut or changed the first passage, the later one would stop working. Or a clear echo: the return plainly changes what the line, image or gesture means. Examples: a lie told, then confessed (95). A gun hidden, then fired (97). A name refused, then given (92). A father's joke, repeated by his son at the funeral (90).
50 to 79: a deliberate callback, or a smaller detail that returns with a purpose. Examples: a running joke told once more (65). A habit seen again (55). The writer would want to know about it before editing either scene.
20 to 49: true but useless. The later passage only continues, restates, explains or reacts to something the reader already has in mind: the main premise, a known problem, a feeling, a recap, or the next step of the same event.
A premise, deadline, goal or worry that is still open cannot pay off by being counted, discussed, confided or felt again, even with a new detail. Example of 20 to 49: "Rent is due Friday" then "Friday is three days away, really two". Example of 20 to 49: "I miss my brother" then he looks at his brother's number.
0 to 19: wrong.
Judge each by its strongest reading of the two passages, not by how the short label puts it.
repeat_of: when a better link in the list is about the same thing coming back, its number; otherwise 0. A lie questioned and the same lie confessed are the same thing, and so are two pairs of lines about one object. Only the weaker ones point to the best one.
reason: one plain sentence, under 30 words, for the writer: what the first passage plants, and how the later one answers, reverses or echoes it. Name the people and things. Do not mention passages, links, quotes or scores.
Return only JSON: {"links":[{"n":1,"kind":"setup","confidence":0,"repeat_of":0,"reason":"..."}]}
"""


def _schema(**lists: dict[str, str]) -> dict[str, Any]:
    """A strict answer format: each named list holds objects with these fields."""
    def listed(fields: dict[str, str]) -> dict[str, Any]:
        return {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": list(fields),
            "properties": {name: {"type": kind} for name, kind in fields.items()}}}
    return {"type": "object", "additionalProperties": False, "required": list(lists),
            "properties": {name: listed(fields) for name, fields in lists.items()}}


_ITEM = {"item": "string", "quote": "string"}
LIST_SCHEMA = _schema(could_return=_ITEM, from_earlier=_ITEM)
MATCH_SCHEMA = _schema(links={"a": "string", "b": "string", "what": "string"})
CHECK_SCHEMA = _schema(links={"n": "integer", "real": "boolean", "what": "string", "first": "string",
                              "quote_a": "string", "quote_b": "string"})
RATE_SCHEMA = _schema(links={"n": "integer", "kind": "string", "confidence": "integer", "repeat_of": "integer", "reason": "string"})

Ask = Callable[[str, dict[str, Any]], dict[str, Any]]


class SetupLinksError(ValueError):
    """A request the writer can fix."""


class _Stopped(Exception):
    pass


_jobs: dict[str, dict[str, Any]] = {}
_guard = threading.RLock()


def _key(root: Path) -> str:
    return str(Path(root).resolve())


def store_path(root: Path) -> Path:
    return Path(root) / ".proseview" / "setup_links.json"


def _load(root: Path) -> dict[str, Any]:
    empty: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "scenes": {}, "links": [], "dismissed": [], "using": {}}
    path = store_path(root)
    if not path.is_file():
        return empty
    try:
        data = json.loads(read_repo_text(path))
    except (OSError, ValueError) as exc:
        # Links added by hand live here, so never write over an unreadable file.
        raise SetupLinksError(
            "Could not read .proseview/setup_links.json. Fix or move that file, then try again.") from exc
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise SetupLinksError("The saved links were made by a different version of Proseview.")
    for name, blank in empty.items():
        if not isinstance(data.get(name), type(blank)):
            data[name] = blank
    return data


def _save(root: Path, data: dict[str, Any]) -> None:
    path = store_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, json.dumps(data, indent=1, ensure_ascii=False))


# ── the manuscript ──────────────────────────────────────────────────────────


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


class _Scene:
    def __init__(self, path: str, raw: str, cfg: Config) -> None:
        fields, body = split_frontmatter(raw)
        fields = fields if isinstance(fields, dict) else {}
        self.path = path
        self.hash = compute_scene_hash(raw)
        self.text = prose_only(extract_scene_text(body)).strip()
        self.word_count = len(self.text.split())
        self.title = str(fields.get("title") or path)
        thread, day = fields.get(cfg.story.thread_field), fields.get(cfg.story.day_field)
        notes = [f"page order: {path}", f"title: {self.title}"]
        if thread:
            notes.append(f"storyline: {thread}")
        if day is not None:
            notes.append(f"{cfg.story.day_field}: {day}")
        self.note = "; ".join(notes)
        # Every word with the file line it sits on, so a quote can be found
        # through line wraps and emphasis marks, and opened where it is.
        self._tokens: list[str] = []
        self._lines: list[int] = []
        lines = raw.split("\n")
        start = len(lines) - len(body.split("\n"))
        for number, line in enumerate(lines[start:], start + 1):
            for word in _words(line):
                self._tokens.append(word)
                self._lines.append(number)

    def find(self, quote: str) -> int | None:
        """The file line where *quote* starts, or None when it is not there."""
        want = _words(quote)
        if not want:
            return None
        size = len(want)
        for i in range(len(self._tokens) - size + 1):
            if self._tokens[i] == want[0] and self._tokens[i:i + size] == want:
                return self._lines[i]
        return None


def _read_scenes(root: Path, cfg: Config) -> dict[str, _Scene]:
    base = resolve_manuscript_dir(Path(root), cfg.manuscript_subdir)
    scenes: dict[str, _Scene] = {}
    for path in iter_scene_paths(base):
        rel = path.relative_to(base).as_posix()
        try:
            scenes[rel] = _Scene(rel, read_repo_text(path), cfg)
        except (OSError, UnicodeDecodeError):
            continue
    return scenes


def read_passages(root: Path, link_id: str) -> dict[str, Any]:
    """Both scenes of one link, paragraph by paragraph, with its words marked."""
    link = next((x for x in _load(root)["links"] if x.get("id") == link_id), None)
    scenes = _read_scenes(root, Config.load(root))
    if link is None or any(link[end]["path"] not in scenes for end in ("setup", "payoff")):
        raise SetupLinksError("That link is gone. Reload to see the current ones.")
    return {"ok": True, "id": link_id, **{
        end: _marked(scenes[link[end]["path"]].text, link[end]["quote"]) for end in ("setup", "payoff")}}


def _marked(text: str, quote: str) -> list[dict[str, Any]]:
    """Paragraphs as plain text; "mark" is the part of one that *quote* covers.
    A quote can run over a paragraph break, so more than one can have it."""
    paragraphs: list[dict[str, Any]] = []
    words: list[tuple[str, int, int, int]] = []
    for block in re.split(r"\n\s*\n", text):
        block = re.sub(r"^[ \t]*(>[ \t]*)+", "", block, flags=re.M)
        plain = re.sub(r"^#+ |[*_\\]", "", " ".join(block.split()))
        if not plain:
            continue
        words += [(m[0].lower(), len(paragraphs), m.start(), m.end()) for m in re.finditer(r"[^\W_]+", plain)]
        paragraphs.append({"text": plain, "mark": None})
    want = _words(quote)
    for i in range(len(words) - len(want) + 1 if want else 0):
        if [w[0] for w in words[i:i + len(want)]] == want:
            for _, n, start, stop in words[i:i + len(want)]:
                mark = paragraphs[n]["mark"]
                paragraphs[n]["mark"] = [mark[0] if mark else start, stop]
            break
    return paragraphs


def _around(text: str, quote: str, reach: int = 500) -> str:
    """The linked words inside >> <<, with up to *reach* characters either side."""
    paragraphs = _marked(text, quote)
    at = [i for i, p in enumerate(paragraphs) if p["mark"]]
    if not at:
        return f">>{quote}<<"
    first, last = paragraphs[at[0]], paragraphs[at[-1]]
    before = " ".join([p["text"] for p in paragraphs[:at[0]]] + [first["text"][:first["mark"][0]]])[-reach:]
    after = " ".join([last["text"][last["mark"][1]:]] + [p["text"] for p in paragraphs[at[-1] + 1:]])[:reach]
    linked = " ".join(paragraphs[i]["text"][slice(*paragraphs[i]["mark"])] for i in at)
    return f"{before}>>{linked}<<{after}"


# ── reading and editing the saved links ─────────────────────────────────────


def _same_quote(a: str, b: str) -> bool:
    x, y = set(_words(a)), set(_words(b))
    return bool(x and y) and len(x & y) >= 0.6 * min(len(x), len(y))


def _same_link(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """The same two scenes, linked by the same words, whichever way round."""
    ends = {b["setup"]["path"]: b["setup"]["quote"], b["payoff"]["path"]: b["payoff"]["quote"]}
    return all(a[e]["path"] in ends and _same_quote(a[e]["quote"], ends[a[e]["path"]]) for e in ("setup", "payoff"))


def _using(cfg: Config, data: dict[str, Any]) -> dict[str, str]:
    """The agent, model and effort for a search: the last ones chosen in the
    Links tab, else the Beat map's. An empty model or effort is the agent's own."""
    return data["using"] or {"agent": cfg.beatmap.agent or "claude", "model": cfg.beatmap.model, "effort": ""}


def _is_read(entry: dict[str, Any] | None, scene: _Scene, mark: str = "hash") -> bool:
    entry = entry or {}
    return entry.get(mark) == scene.hash and entry.get("version") == LIST_VERSION


def get_setup_links(root: Path) -> dict[str, Any]:
    """The links as they stand against the files now, and any run in progress."""
    cfg = Config.load(root)
    with _guard:
        # Together: once a run reads as finished, its links must be here too.
        job = job_status(root)
        data = _load(root)
    scenes = _read_scenes(root, cfg)
    links = []
    for link in data["links"]:
        if any(link[end]["path"] not in scenes for end in ("setup", "payoff")):
            continue
        shown = dict(link)
        for end in ("setup", "payoff"):
            shown[end] = {**link[end], "line": scenes[link[end]["path"]].find(link[end]["quote"])}
        links.append(shown)
    readable = {p: s for p, s in scenes.items() if s.word_count >= MIN_WORDS}
    pending = [p for p, s in readable.items() if not _is_read(data["scenes"].get(p), s)]
    again = [p for p in pending if (data["scenes"].get(p) or {}).get("hash") == readable[p].hash]
    return {
        "ok": True,
        "links": links,
        "dismissed": data["dismissed"],
        "read": len(readable) - len(pending) + len(again),
        "pending": pending,
        "again": len(again),
        "unexplained": sum(not x.get("reason") for x in links),
        "updated_at": data.get("updated_at", ""),
        "using": _using(cfg, data),
        "job": job,
    }


def is_whole(value: Any) -> bool:
    """A whole number. ``True`` and ``False`` are ints in Python, but not here."""
    return isinstance(value, int) and not isinstance(value, bool)


def _clean(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _link_from_writer(scenes: dict[str, _Scene], body: dict[str, Any], links: list[dict[str, Any]]) -> dict[str, Any]:
    link: dict[str, Any] = {"id": uuid.uuid4().hex[:12], "what": _clean(body.get("what"), LABEL_MAX), "source": "writer"}
    if not link["what"]:
        raise SetupLinksError("Say what the link is about")
    if body.get("reason"):
        link["reason"] = _clean(body["reason"], REASON_MAX)
    if body.get("kind") in ("setup", "echo"):
        link["kind"] = body["kind"]
    for end in ("setup", "payoff"):
        given = body.get(end) if isinstance(body.get(end), dict) else {}
        path, quote = str(given.get("path") or ""), _clean(given.get("quote"), QUOTE_MAX)
        if path not in scenes:
            raise SetupLinksError("Choose the other scene")
        if scenes[path].find(quote) is None:
            raise SetupLinksError(f"That quote is not in {scenes[path].title}. Copy it exactly from the scene.")
        link[end] = {"path": path, "quote": quote}
    if link["setup"]["path"] == link["payoff"]["path"]:
        raise SetupLinksError("Choose two different scenes")
    if any(_same_link(link, other) for other in links):
        raise SetupLinksError(f"“{link['what']}” is already linked")
    return link


#: What every chat is told, so it can read the saved links and propose changes.
CHAT_NOTE = (
    "Links across scenes: the writer's saved setups and payoffs are in .proseview/setup_links.json, when it exists "
    "(git-ignored, so searches skip it; read it directly). Use its \"links\" list; \"dismissed\" holds links the "
    "writer removed. Each has \"id\", \"what\" (a short label), \"setup\" and \"payoff\" with \"path\" and \"quote\", "
    "\"kind\" (\"setup\", or \"echo\" for a line, image or gesture that returns with a new meaning), \"reason\" (one "
    "sentence on why they are linked) and \"confidence\" (0 to 100, how sure the search was; you cannot set it). "
    "When the writer asks to add, change, remove or put back links, never edit that file. Read it again for the "
    "current ids, then output one ```proseview:links-patch block with only the keys you need: "
    "{\"add\": [{\"what\": \"...\", \"kind\": \"setup\", \"reason\": \"...\", \"setup\": {\"path\": \"...\", \"quote\": \"...\"}, \"payoff\": {\"path\": \"...\", "
    "\"quote\": \"...\"}}], \"change\": [{\"id\": \"...\", plus the fields that change}], \"remove\": [\"id\"], "
    "\"restore\": [\"id from dismissed\"]}. Quotes are exact words from the scene, at most 400 characters, and the two "
    "scenes differ. Proseview shows it as a card, and nothing changes until the writer clicks Apply."
)
PATCH_MAX = 100


def _patch(root: Path, patch: Any, data: dict[str, Any]) -> dict[str, Any]:
    """Apply a chat's changes to *data*, all or none, and return the patch that
    takes them back."""
    patch = patch if isinstance(patch, dict) else {}
    lists = {key: patch.get(key) if isinstance(patch.get(key), list) else [] for key in ("add", "change", "remove", "restore")}
    if not 0 < sum(map(len, lists.values())) <= PATCH_MAX:
        raise SetupLinksError(f"Send between 1 and {PATCH_MAX} changes")
    if not all(isinstance(x, dict) for x in lists["add"] + lists["change"]):
        raise SetupLinksError("Those changes are not in the right form")
    scenes = _read_scenes(root, Config.load(root))
    back: dict[str, Any] = {"change": [], "remove": [], "restore": []}

    def take(source: str, link_id: Any) -> dict[str, Any]:
        found = next((x for x in data[source] if x.get("id") == link_id), None)
        if found is None:
            raise SetupLinksError("One of those links is gone. Ask again to use the current ones.")
        data[source].remove(found)
        return found

    for link_id in lists["remove"]:
        data["dismissed"].append(take("links", link_id))
        back["restore"].append(link_id)
    for link_id in lists["restore"]:
        data["links"].append(take("dismissed", link_id))
        back["remove"].append(link_id)
    for change in lists["change"]:
        at = next((i for i, x in enumerate(data["links"]) if x.get("id") == change.get("id")), 0)
        old = take("links", change.get("id"))
        given = {end: {**old[end], **change[end]} if isinstance(change.get(end), dict) else old[end] for end in ("setup", "payoff")}
        # The old reason is about the old words, so it goes when they do.
        same = _same_link(old, {**old, **given})
        # An empty kind or reason clears it; one that is left out stays.
        kind, reason = change.get("kind"), change.get("reason")
        new = _link_from_writer(scenes, {"what": change.get("what") or old["what"], "kind": old.get("kind") if kind is None else kind,
                                         "reason": (old.get("reason") if same else "") if reason is None else reason, **given}, data["links"])
        # New words make it the writer's link. With the words the search found,
        # still there or put back (an Undo), it is still the search's, with its
        # rating; "found" remembers them.
        found = old.get("found") or ({key: old[key] for key in ("setup", "payoff", "confidence", "score") if key in old}
                                     if old.get("source") == "agent" else None)
        if found and all(new[end] == {key: found[end][key] for key in ("path", "quote")} for end in ("setup", "payoff")):
            new.update({"source": "agent", **{key: found[key] for key in ("confidence", "score") if key in found}})
        elif found:
            new["found"] = found
        data["links"].insert(at, {**new, "id": old["id"]})
        # The old words count as removed, or the next search would find them again.
        if not _same_link(old, new):
            data["dismissed"].append({**old, "id": uuid.uuid4().hex[:12]})
        back["change"].append({"kind": "", "reason": "", **{key: old[key] for key in ("id", "what", "setup", "payoff", "kind", "reason") if key in old}})
    for item in lists["add"]:
        new = _link_from_writer(scenes, item, data["links"])
        data["links"].append(new)
        back["remove"].append(new["id"])
    data["dismissed"] = [d for d in data["dismissed"] if not any(_same_link(d, x) for x in data["links"])]
    return {key: value for key, value in back.items() if value}


def edit_setup_links(root: Path, body: dict[str, Any]) -> dict[str, Any]:
    """Add a link by hand, dismiss one, put a dismissed one back, or apply a
    chat's patch (the answer then has "undo", the patch that reverses it)."""
    action = str(body.get("action") or "")
    extra: dict[str, Any] = {}
    with _guard:
        data = _load(root)
        if action == "add":
            link = _link_from_writer(_read_scenes(root, Config.load(root)), body, data["links"])
            data["dismissed"] = [d for d in data["dismissed"] if not _same_link(d, link)]
            data["links"].append(link)
        elif action == "patch":
            extra["undo"] = _patch(root, body.get("patch"), data)
        elif action in ("dismiss", "restore"):
            source, target = ("links", "dismissed") if action == "dismiss" else ("dismissed", "links")
            match = next((x for x in data[source] if x.get("id") == body.get("id")), None)
            if match is None:
                raise SetupLinksError("That link is gone. Reload to see the current ones.")
            data[source].remove(match)
            data[target].append(match)
        else:
            raise SetupLinksError("Unknown action")
        _save(root, data)
    return {**get_setup_links(root), **extra}


# ── the run ─────────────────────────────────────────────────────────────────


def job_status(root: Path) -> dict[str, Any] | None:
    with _guard:
        job = _jobs.get(_key(root))
        if not job:
            return None
        return {k: list(v) if isinstance(v, list) else v for k, v in job.items() if k != "holders"}


def stop_run(root: Path) -> None:
    with _guard:
        job = _jobs.get(_key(root))
        if not job or not job["active"]:
            return
        job["stopped"] = True
        holders = list(job["holders"])
    for holder in holders:
        holder.cancelled = True
        if callable(holder.interrupt):
            holder.interrupt()
        holder.done.set()


def start_run(root: Path, body: dict[str, Any], discuss_manager: Any) -> dict[str, Any]:
    """Read new and changed scenes, in one chapter folder or the whole book."""
    cfg = Config.load(root)
    if discuss_manager is None or not hasattr(discuss_manager, "_client_for"):
        raise SetupLinksError("No agent is available to read the scenes.")
    from .discuss import DISCUSS_AGENTS, ContextError, normalized_model_selection
    chosen = body.get("using")
    if chosen is not None:
        if not isinstance(chosen, dict) or chosen.get("agent") not in DISCUSS_AGENTS:
            raise SetupLinksError("Choose Claude, Codex or Agy")
        try:
            chosen = {"agent": chosen["agent"], **normalized_model_selection(chosen)}
        except ContextError as exc:
            raise SetupLinksError(str(exc)) from exc
    scope = str(body.get("scope") or "").strip("/")
    with _guard:
        data = _load(root)  # an unreadable file stops the run before it spends anything
        job = _jobs.get(_key(root))
        if job and job["active"]:
            raise SetupLinksError("Links are already being found.")
        if chosen and chosen != data["using"]:
            data["using"] = chosen
            _save(root, data)
        using = _using(cfg, data)
        job = {"active": True, "stage": "read", "done": 0, "total": 0, "found": 0, "failed": 0,
               "error": "", "stopped": False, "using": using, "doing": [], "recent": [], "holders": set()}
        _jobs[_key(root)] = job

    def ask(prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        for last in (False, True):
            try:
                return _parse_json(_ask_agent(root, discuss_manager, using, prompt, schema, job))
            except ValueError:
                # Quoted dialogue sometimes breaks the JSON; ask once more.
                if last:
                    raise
        raise AssertionError

    threading.Thread(target=_run, args=(Path(root), cfg, scope, ask, job), daemon=True, name="setup-links").start()
    return get_setup_links(root)


def _parse_json(raw: str) -> dict[str, Any]:
    start = raw.find("{")
    if start < 0:
        raise ValueError("The agent's answer had no list in it.")
    text = raw[start:]
    # An answer sometimes ends one brace short.
    for candidate in (text[:text.rfind("}") + 1], text.rstrip("` \n") + "}"):
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise ValueError("The agent's answer could not be read.")


def _ask_agent(root: Path, manager: Any, using: dict[str, str], prompt: str,
               schema: dict[str, Any], job: dict[str, Any]) -> str:
    from .discuss import _AGENT_LABELS, _OneOff
    _agent_name = lambda name: _AGENT_LABELS.get(name, name.title())  # noqa: E731

    agent = using["agent"]
    client = manager._client_for(agent)
    if not client:
        raise RuntimeError(f"{_agent_name(agent)} could not be started.")
    thread_params: dict[str, Any] = {"cwd": str(root), "approvalPolicy": "never", "ephemeral": True}
    if agent == "claude":
        thread_params.update({"tools": [], "settingSources": [], "mcpServers": {}})
    elif agent == "codex":
        thread_params["config"] = {"project_doc_max_bytes": 0}
    turn_params: dict[str, Any] = {
        "input": [{"type": "text", "text": prompt}], "approvalPolicy": "never",
        "sandboxPolicy": {"type": "readOnly", "networkAccess": False}, "mayWrite": False,
        "outputSchema": schema,
    }
    turn_params.update({key: using[key] for key in ("model", "effort") if using[key]})
    holder = _OneOff()
    with _guard:
        if job["stopped"]:
            raise _Stopped()
        job["holders"].add(holder)
    try:
        ok = manager._run_ephemeral_attempt(
            client=client, one_off=holder, agent=agent, method="thread/start",
            thread_params=thread_params, turn_params=turn_params, timeout=REQUEST_TIMEOUT)
        if job["stopped"]:
            raise _Stopped()
        if not ok:
            raise RuntimeError(holder.error or f"{_agent_name(agent)} did not answer.")
        return holder.text
    finally:
        with _guard:
            job["holders"].discard(holder)


def _each(job: dict[str, Any], stage: str, items: list[Any], work: Callable[[Any], None],
          label: Callable[[Any], str]) -> None:
    """Run *work* over *items* a few at a time, with what is being done now in
    job["doing"]. One failure skips that item; when every item fails, the run
    stops with the reason."""
    with _guard:
        job.update(stage=stage, done=0, total=len(items), doing=[])
    errors: list[str] = []

    def one(item: Any) -> None:
        if job["stopped"]:
            return
        now = label(item)
        with _guard:
            job["doing"].append(now)
        try:
            work(item)
        except _Stopped:
            return
        except Exception as exc:  # noqa: BLE001 - an agent can fail in many ways
            with _guard:
                errors.append(str(exc))
                job["failed"] += 1
        finally:
            with _guard:
                job["done"] += 1
                job["doing"].remove(now)

    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, items))
    if job["stopped"]:
        raise _Stopped()
    if items and len(errors) == len(items):
        raise RuntimeError(errors[0])


def _items(value: Any, scene: _Scene) -> list[dict[str, str]]:
    kept = []
    for x in value if isinstance(value, list) else []:
        if not isinstance(x, dict):
            continue
        item, quote = _clean(x.get("item"), LABEL_MAX), _clean(x.get("quote"), QUOTE_MAX)
        if item and scene.find(quote) is not None:
            kept.append({"item": item, "quote": quote})
    return kept


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def _run(root: Path, cfg: Config, scope: str, ask: Ask, job: dict[str, Any]) -> None:
    try:
        _find_links(root, cfg, scope, ask, job)
    except _Stopped:
        pass
    except Exception as exc:  # noqa: BLE001 - shown to the writer in the panel
        with _guard:
            job["error"] = str(exc)[:300]
    finally:
        with _guard:
            job["active"] = False


def _find_links(root: Path, cfg: Config, scope: str, ask: Ask, job: dict[str, Any]) -> None:
    scenes = {p: s for p, s in _read_scenes(root, cfg).items() if s.word_count >= MIN_WORDS}
    with _guard:
        saved = _load(root)["scenes"]
    lists = {p: v for p, v in saved.items() if p in scenes}
    todo = [p for p, s in scenes.items()
            if not _is_read(lists.get(p), s) and (not scope or p.startswith(scope + "/"))]

    # 1. Lists. "hash" is set only when a whole run gets through, so a stopped
    # run picks its scenes up again; "read_hash" lets it reuse their lists.
    def read(path: str) -> None:
        if _is_read(saved.get(path), scenes[path], "read_hash"):
            return
        answer = ask(LIST_PROMPT + scenes[path].text, LIST_SCHEMA)
        entry = {"read_hash": scenes[path].hash, "version": LIST_VERSION,
                 "could_return": _items(answer.get("could_return"), scenes[path]),
                 "from_earlier": _items(answer.get("from_earlier"), scenes[path])}
        with _guard:
            lists[path] = entry
            fresh = _load(root)
            fresh["scenes"][path] = entry
            _save(root, fresh)

    _each(job, "read", todo, read, lambda p: f"Reading {scenes[p].title}")
    focus = [p for p in todo if _is_read(lists.get(p), scenes[p], "read_hash")]

    # 2. Match each group of new scenes against every scene read so far.
    order = [p for p in scenes if p in lists]
    index: dict[str, str] = {}
    rows: dict[str, str] = {}
    for number, path in enumerate(order, 1):
        lines = [f"## Scene {number} ({scenes[path].note})"]
        for kind, letter in (("could_return", "r"), ("from_earlier", "e")):
            for i, item in enumerate(lists[path].get(kind) or [], 1):
                name = f"s{number}{letter}{i}"
                index[name] = path
                lines.append(f'{name} {item["item"]} | "{item["quote"]}"')
        rows[path] = "\n".join(lines)
    pairs: dict[tuple[str, str], dict[tuple[str, ...], str]] = {}

    def match(group: list[str]) -> None:
        answer = ask(MATCH_PROMPT + "\nFOCUS SCENES:\n" + "\n".join(rows[p] for p in group)
                     + "\n\nOTHER SCENES:\n" + "\n".join(rows[p] for p in order if p not in group), MATCH_SCHEMA)
        for link in _dicts(answer.get("links")):
            ids = (str(link.get("a")), str(link.get("b")))
            if ids[0] not in index or ids[1] not in index or index[ids[0]] == index[ids[1]]:
                continue
            first, second = sorted((index[ids[0]], index[ids[1]]), key=order.index)
            with _guard:
                pairs.setdefault((first, second), {})[tuple(sorted(ids))] = _clean(link.get("what"), LABEL_MAX)

    groups = [focus[i:i + MATCH_GROUP] for i in range(0, len(focus), MATCH_GROUP)] if len(order) > 1 else []
    _each(job, "match", groups, match, lambda g: f"Looking for what returns in {scenes[g[0]].title}"
          + (f" and {len(g) - 1} more" if len(g) > 1 else ""))

    # 3. Check every match against the two scenes themselves.
    def check(pair: tuple[str, str]) -> None:
        a, b = scenes[pair[0]], scenes[pair[1]]
        wanted = "\n".join(f"{n}. {what}" for n, what in enumerate(pairs[pair].values(), 1))
        answer = ask(f"{CHECK_PROMPT}\nPROPOSED LINKS:\n{wanted}\n\nSCENE A ({a.note}):\n{a.text}"
                     f"\n\nSCENE B ({b.note}):\n{b.text}", CHECK_SCHEMA)
        # An answer that arrives just as the writer stops is still saved: it is
        # paid for and checked, and "Stopped" promises to keep what was found.
        with _guard:
            fresh = _load(root)
            known = fresh["links"] + fresh["dismissed"]
            for link in _dicts(answer.get("links")):
                ends = [{"path": s.path, "quote": _clean(link.get(q), QUOTE_MAX)}
                        for s, q in ((a, "quote_a"), (b, "quote_b"))]
                if link.get("real") is not True or a.find(ends[0]["quote"]) is None or b.find(ends[1]["quote"]) is None:
                    continue
                if str(link.get("first")).strip().upper() == "B":
                    ends.reverse()
                new = {"id": uuid.uuid4().hex[:12], "what": _clean(link.get("what"), LABEL_MAX) or "Setup and payoff",
                       "setup": ends[0], "payoff": ends[1], "source": "agent"}
                if not any(_same_link(new, other) for other in known):
                    fresh["links"].append(new)
                    known.append(new)
                    job["found"] += 1
                    job["recent"] = [*job["recent"], new["what"]][-3:]
            _save(root, fresh)

    _each(job, "check", list(pairs), check, lambda p: f"Comparing {scenes[p[0]].title} with {scenes[p[1]].title}")

    # 4. Seen side by side: say why each is linked, and drop the new ones that
    # are true but useless, and repeats. Links saved before this step existed
    # get their reason here too, and stay whatever it finds. A link without a
    # rating is kept, so a failed request never loses one.
    everything = _read_scenes(root, cfg)
    saved_links = [x for x in _load(root)["links"] if all(x[e]["path"] in everything for e in ("setup", "payoff"))]
    unrated = sorted((x for x in saved_links if not x.get("reason")), key=lambda x: (x["payoff"]["path"], x["setup"]["path"]))

    def rate(group: list[dict[str, Any]]) -> None:
        rows = "\n\n".join(
            f'{n}. {x["what"]}' + "".join(f'\n{name} ({everything[x[end]["path"]].title}): {_around(everything[x[end]["path"]].text, x[end]["quote"])}'
                                         for name, end in (("EARLIER", "setup"), ("LATER", "payoff"))) for n, x in enumerate(group, 1))
        paths = {x["payoff"]["path"] for x in group}
        kept = [x for x in saved_links if x.get("reason") and x["payoff"]["path"] in paths]
        known = "\n".join(f'{n}. {x["what"]}: "{x["setup"]["quote"]}" then "{x["payoff"]["quote"]}"'
                          for n, x in enumerate(kept, len(group) + 1))
        answer = ask(f"{RATE_PROMPT}\nLINKS TO JUDGE:\n{rows}"
                     + (f"\n\nALREADY SAVED, only for repeat_of:\n{known}" if kept else ""), RATE_SCHEMA)
        numbered = {row["n"]: row for row in _dicts(answer.get("links"))
                    if is_whole(row.get("n")) and 0 < row["n"] <= len(group)}
        rated = {group[n - 1]["id"]: row for n, row in numbered.items()}

        def stays(n: Any) -> bool:
            """Whether link *n* is worth keeping, and is not itself a repeat."""
            row = numbered.get(n, {"confidence": USEFUL if isinstance(n, int) and len(group) < n <= len(group) + len(kept) else 0})
            return is_whole(row.get("confidence")) and row["confidence"] >= USEFUL and not row.get("repeat_of")
        with _guard:
            fresh = _load(root)
            weak = []
            for link in fresh["links"]:
                row = rated.get(link["id"])
                if not row or link.get("reason"):
                    continue
                if is_whole(row.get("confidence")) and link.get("source") == "agent":
                    # An earlier Proseview rated these 0 to 3 and kept them.
                    if "score" not in link and "confidence" not in link and (row["confidence"] < USEFUL or stays(row.get("repeat_of"))):
                        weak.append(link)
                    link["confidence"] = min(100, max(0, row["confidence"]))
                    link.pop("score", None)
                link.setdefault("kind", "echo" if str(row.get("kind")).strip().lower() == "echo" else "setup")
                link["reason"] = _clean(row.get("reason"), REASON_MAX)
            job["found"] = max(0, job["found"] - len(weak))
            fresh["links"] = [x for x in fresh["links"] if x not in weak]
            _save(root, fresh)

    # The links are found and saved by now: a rating that fails is tried again
    # by the next run rather than failing this one. So it is not counted in
    # "failed" on purpose: that number would keep the scenes unread. The page
    # shows the links left "without a reason", with a button to add them.
    failed = job["failed"]
    try:
        _each(job, "rate", [unrated[i:i + RATE_GROUP] for i in range(0, len(unrated), RATE_GROUP)], rate,
              lambda g: f"Working out why {len(g)} links matter" if len(g) > 1 else "Working out why the link matters")
    except RuntimeError:
        # With nothing new to read, the reasons were all this run was for.
        if not todo:
            raise
    job["failed"] = failed

    with _guard:
        fresh = _load(root)
        now = _read_scenes(root, cfg)
        if not job["failed"]:
            for path in focus:
                if path in fresh["scenes"]:
                    fresh["scenes"][path]["hash"] = scenes[path].hash
        fresh["scenes"] = {p: v for p, v in fresh["scenes"].items() if p in now}

        def holds(link: dict[str, Any]) -> bool:
            return all(link[e]["path"] in now and now[link[e]["path"]].find(link[e]["quote"]) is not None
                       for e in ("setup", "payoff"))

        def in_scope(link: dict[str, Any]) -> bool:
            return not scope or any(link[e]["path"].startswith(scope + "/") for e in ("setup", "payoff"))

        # A link the agent found goes once its words are gone, if this run read
        # its chapter: elsewhere nothing has looked for a new one yet. One the
        # writer added stays, marked, so they can fix or remove it.
        fresh["links"] = [x for x in fresh["links"] if x.get("source") == "writer" or holds(x) or not in_scope(x)]
        fresh["updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        _save(root, fresh)
