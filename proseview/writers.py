"""Writer of the day: a portrait and two true stories about a writer's life.

Shown in the Reading Room. A caller may pass a suggested writer; without one,
Proseview picks from a starter list of classic and contemporary authors.

Nothing here is shown on trust:

* Portraits and descriptions come live from Wikipedia, and only images hosted
  on Wikimedia Commons (freely licensed) are used, with their credit line.
* Each card tells two things: how the writer worked ("At the desk") and their
  life away from it ("Off the page"). A fact is shown only when its names and
  numbers appear in the writer's Wikipedia article; one that does not check
  out is dropped, not guessed.

Fetches happen only while the Reading Room builds its issue, and send nothing
but the author's name. Results are cached (the Reading Room passes its own
cache folder) for 30 days.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable

from . import __version__

CACHE_TTL_SECONDS = 30 * 24 * 3600
_INCOMPLETE_TTL_SECONDS = 3600
_TIMEOUT = 6.0
_USER_AGENT = f"Proseview/{__version__} (local writing app)"
_WRITER_WORDS = re.compile(
    r"novelist|writer|author|poet|playwright|essayist|journalist|dramatist|storyteller",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Writer:
    #: Wikipedia article title, with underscores.
    title: str
    name: str
    era: str  # "classic" or "contemporary"
    #: Moments this writer speaks to: comeback, steady, start, rewrite, finish.
    moods: tuple[str, ...]
    #: How they worked: routines, rituals, odd conditions at the desk.
    habit: str
    #: Their life off the page: jobs, detours, setbacks, quirks.
    life: str

    @property
    def facts(self) -> tuple[str, str]:
        return (self.habit, self.life)


# Facts are about the writing life, and each names something (a book, a
# place, a year) that the Wikipedia article must also contain.
WRITERS: tuple[Writer, ...] = (
    # Classic
    Writer("Anthony_Trollope", "Anthony Trollope", "classic", ("steady",),
           "He wrote his early novels while working as a Post Office inspector, sometimes dipping into the lost-letter box for ideas.",
           "His first years at the Post Office earned him a reputation for unpunctuality and insubordination."),
    Writer("Ray_Bradbury", "Ray Bradbury", "classic", ("finish", "steady"),
           "He wrote Fahrenheit 451 on typewriters rented at ten cents per half-hour in UCLA's Powell Library. The draft cost him $9.80.",
           "His first pay as a writer came at 14, for a joke he sold to George Burns."),
    Writer("Mary_Shelley", "Mary Shelley", "classic", ("start",),
           "Frankenstein began around a log fire at Byron's villa, when he proposed that everyone write a ghost story.",
           "As a girl she read her father's children's books on Roman and Greek history while they were still in manuscript."),
    Writer("Fyodor_Dostoevsky", "Fyodor Dostoevsky", "classic", ("finish",),
           "He promised his editor The Gambler by November before writing a word of it, then dictated it to a twenty-year-old stenographer, Anna Snitkina.",
           "He lost nearly all his money gambling in Wiesbaden and Baden-Baden."),
    Writer("Thomas_Carlyle", "Thomas Carlyle", "classic", ("comeback", "rewrite"),
           "When Mill's housemaid took his only manuscript of The French Revolution for wastepaper, he wrote the volume again.",
           "At nearly fourteen he walked a hundred miles from home to attend the University of Edinburgh."),
    Writer("Virginia_Woolf", "Virginia Woolf", "classic", ("start", "steady"),
           "Her writing room was in the basement of 52 Tavistock Square, where she and Leonard also ran the Hogarth Press.",
           "She began a new diary in 1897, at fifteen, and filled notebooks with fragments and sketches."),
    Writer("Charles_Dickens", "Charles Dickens", "classic", ("steady", "finish"),
           "As a young man he went to the theatre every day for three years, and once landed an acting audition at Covent Garden.",
           "At 12 he left school to work in a boot-blacking factory while his father was in the Marshalsea debtors' prison."),
    Writer("Jane_Austen", "Jane Austen", "classic", ("start", "comeback"),
           "She copied twenty-nine early works into three notebooks she titled Volume the First, Volume the Second and Volume the Third.",
           "Only about 160 of her letters survive; her sister Cassandra is believed to have destroyed most of them."),
    Writer("Agatha_Christie", "Agatha Christie", "classic", ("start",),
           "She drew on daily life at archaeological digs for Murder in Mesopotamia.",
           "In Waikiki she was among the first Britons to surf standing up."),
    Writer("Franz_Kafka", "Franz Kafka", "classic", ("steady",),
           "He chose a job at the Worker's Accident Insurance Institute because it left more room to write; his father called it a bread job.",
           "At university in Prague he began studying chemistry and switched to law after two weeks."),
    Writer("Harper_Lee", "Harper Lee", "classic", ("comeback", "start"),
           "In New York City she worked in a bookstore and as an airline reservation agent, writing in her spare time.",
           "Friends gave her a year's wages as a Christmas gift so she could write full time; the result was To Kill a Mockingbird."),
    Writer("Kurt_Vonnegut", "Kurt Vonnegut", "classic", ("steady", "start"),
           "He worked as a night reporter for the City News Bureau while studying at the University of Chicago.",
           "As a prisoner of war he survived the bombing of Dresden in the meat locker of a slaughterhouse."),
    Writer("Octavia_E._Butler", "Octavia E. Butler", "classic", ("comeback", "steady"),
           "She took undemanding temp jobs so she could rise at two or three in the morning to write, and kept it up until 1978.",
           "At 12 she watched Devil Girl from Mars and decided she could write a better story."),
    Writer("John_le_Carré", "John le Carré", "classic", ("steady",),
           "He began his first novel, Call for the Dead, while still an active MI5 officer.",
           "He wrote under a pen name because Foreign Office staff were forbidden to publish under their own names."),
    # Contemporary
    Writer("Stephen_King", "Stephen King", "contemporary", ("comeback", "finish"),
           "His wife Tabitha rescued the first pages of Carrie from the bin and urged him to finish it.",
           "He published five novels as Richard Bachman until a bookstore clerk found records at the Library of Congress naming him."),
    Writer("Haruki_Murakami", "Haruki Murakami", "contemporary", ("start", "steady"),
           "He wrote Hear the Wind Sing in brief stretches at night, after working days at his jazz bar, Peter Cat.",
           "He didn't start running until he was 33, and later finished a 100 km ultramarathon around Lake Saroma."),
    Writer("Toni_Morrison", "Toni Morrison", "contemporary", ("steady", "start"),
           "She wrote The Bluest Eye getting up every morning at 4 am, while raising two children on her own.",
           "As an editor she championed new writers, including Toni Cade Bambara and Gayl Jones."),
    Writer("George_Saunders", "George Saunders", "contemporary", ("steady", "comeback"),
           "From 1989 to 1996 he wrote around a day job as a technical writer and geophysical engineer in Rochester, New York.",
           "He and his wife got engaged within three weeks of meeting, a record he says still stands at the Syracuse Creative Writing Program."),
    Writer("N._K._Jemisin", "N. K. Jemisin", "contemporary", ("finish", "steady"),
           "For years she wrote around a day job that GQ described as counseling psychologist.",
           "In 2016 a Patreon campaign raised enough for her to quit counseling and write full time."),
    Writer("Andy_Weir", "Andy Weir", "contemporary", ("steady", "start"),
           "He researched The Martian obsessively, from orbital mechanics to conditions on Mars and botany.",
           "Before novels he was a programmer, and worked on the video game Warcraft II at Blizzard."),
    Writer("Ann_Patchett", "Ann Patchett", "contemporary", ("steady",),
           "She wrote her first novel, The Patron Saint of Liars, during a fellowship at the Fine Arts Work Center in Provincetown.",
           "In 2010 she co-founded Parnassus Books in Nashville, which later added a bookmobile."),
    Writer("Ted_Chiang", "Ted Chiang", "contemporary", ("steady", "rewrite"),
           "He began submitting science fiction stories to magazines at 15, and has long written around a job as a technical writer in software.",
           "His novella Story of Your Life became the film Arrival, directed by Denis Villeneuve."),
    Writer("Elena_Ferrante", "Elena Ferrante", "contemporary", ("steady",),
           "She has kept her identity secret since her 1992 debut, and says anonymity is key to how she writes.",
           "Her children's book, The Beach at Night, is about a doll forgotten on the beach."),
    Writer("Brandon_Sanderson", "Brandon Sanderson", "contemporary", ("comeback", "finish"),
           "As a student he worked nights as a hotel auditor in Provo, Utah, because the job let him write while he worked.",
           "His Kickstarter for four secret novels raised $15 million in its first 24 hours."),
    Writer("Margaret_Atwood", "Margaret Atwood", "contemporary", ("finish", "steady"),
           "She invented the LongPen, a device that lets a writer sign documents remotely by robot.",
           "Her first non-fiction book, Survival, helped define Canadian literature as a field of its own."),
    Writer("Kazuo_Ishiguro", "Kazuo Ishiguro", "contemporary", ("finish", "start"),
           "He meant to be a songwriter, and says the first-person voice of novels like A Pale View of Hills came from writing songs.",
           "Before his novels he worked as a grouse beater at Balmoral Castle."),
    Writer("Arundhati_Roy", "Arundhati Roy", "contemporary", ("start",),
           "She trained as an architect at the School of Planning and Architecture in New Delhi before turning to fiction.",
           "She wrote and appeared in In Which Annie Gives It Those Ones (1989), a film about her student days."),
    Writer("Ocean_Vuong", "Ocean Vuong", "contemporary", ("start", "rewrite"),
           "He studied English literature at Brooklyn College under the novelist Ben Lerner.",
           "His mother had him at 18 while working in a hair salon in Saigon; he grew up in Glastonbury, Connecticut."),
    Writer("Chimamanda_Ngozi_Adichie", "Chimamanda Ngozi Adichie", "contemporary", ("start",),
           "Many of her novels are set in Nsukka, the university town where she grew up.",
           "She studied medicine and pharmacy at the University of Nigeria for a year and a half before moving to the United States."),
    Writer("Han_Kang", "Han Kang", "contemporary", ("steady",),
           "She quit her job as a reporter at Saemteo magazine to write full time.",
           "The musician Han Jeong-rim persuaded her to sing and record songs she had written herself."),
)

_MOOD_REASONS = {
    "comeback": "for coming back to a draft",
    "steady": "for small, steady sessions",
    "start": "for finding the way in",
    "rewrite": "for a scene you're reworking",
    "finish": "for getting to the end",
}


def mood_for(days_away: int | None, status: str = "", words: int = 0) -> str:
    """The moment the writer is in, from how long they've been away and the scene."""
    status = (status or "").strip().lower()
    if days_away is not None and days_away >= 7:
        return "comeback"
    if status in ("revision", "revising", "rewrite", "in revision"):
        return "rewrite"
    if words and words < 300:
        return "start"
    if days_away is not None and days_away >= 2:
        return "comeback"
    return "steady"


def reason_for(mood: str, days_away: int | None) -> str:
    if mood == "comeback" and days_away:
        return f"Picked for today: you're back after {days_away} {'day' if days_away == 1 else 'days'} away."
    return f"Picked for today: {_MOOD_REASONS.get(mood, _MOOD_REASONS['steady'])}."


def pick_writer(
    mood: str,
    *,
    seed: str | None = None,
    exclude: set[str] | frozenset[str] = frozenset(),
) -> Writer:
    """A writer for *mood*, rotating by *seed* (default: today) and skipping *exclude*."""
    seed = seed or date.today().isoformat()
    pool = [w for w in WRITERS if mood in w.moods and w.title not in exclude]
    if not pool:
        pool = [w for w in WRITERS if w.title not in exclude] or list(WRITERS)
    digest = int(hashlib.sha256(f"{seed}:{mood}".encode()).hexdigest(), 16)
    return pool[digest % len(pool)]


def writer_by_title(title: str) -> Writer | None:
    key = normalize_title(title)
    return next((w for w in WRITERS if normalize_title(w.title) == key), None)


# ---------------------------------------------------------------- grounding

_COMMON_CAPS = {
    "a", "an", "and", "as", "at", "between", "by", "for", "from", "he", "her", "his",
    "in", "it", "its", "of", "on", "she", "the", "their", "they", "to", "when", "while",
    "with", "after", "before", "during", "facing", "friends", "later", "long", "many",
}


def _normalize(text: str) -> str:
    text = (text or "").replace("‘", "'").replace("’", "'")
    text = text.replace("“", '"').replace("”", '"').replace("–", "-").replace("—", "-")
    return " ".join(text.split()).lower()


def fact_anchors(fact: str, name: str = "") -> list[str]:
    """The names and numbers in *fact* that its source must also contain."""
    name_tokens = {t.lower() for t in re.findall(r"[\wÀ-ɏ]+", name)}
    anchors: list[str] = []
    for sentence in re.split(r"(?<=[.;!?])\s+", fact.strip()):
        tokens = re.findall(r"[\wÀ-ɏ][\wÀ-ɏ'\-]*", sentence)
        for idx, token in enumerate(tokens):
            token = re.sub(r"'s$", "", token)
            low = token.lower()
            if token.isdigit():
                anchors.append(low)
            elif token[:1].isupper() and idx > 0 and low not in _COMMON_CAPS and low not in name_tokens:
                anchors.append(low)
    return list(dict.fromkeys(anchors))


def fact_is_grounded(fact: str, article: str, name: str = "") -> bool:
    """True when *fact* has something checkable and *article* contains all of it."""
    anchors = fact_anchors(fact, name)
    if not anchors:
        return False
    hay = _normalize(article)
    return all(anchor in hay for anchor in anchors)


# ---------------------------------------------------------------- fetching

Fetcher = Callable[[str], bytes]


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "application/json, image/*"})
    with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:  # noqa: S310 -- fixed https hosts below
        return resp.read(2_000_000)


def normalize_title(title: str) -> str:
    return " ".join(str(title or "").replace("_", " ").split()).strip()


def writers_cache_dir(repo_root: Path) -> Path:
    return repo_root / ".proseview" / "reentry" / "writers"


def _slug(title: str) -> str:
    key = normalize_title(title)
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
    stem = re.sub(r"[^a-zA-Z0-9]+", "-", key).strip("-").lower()[:40] or "writer"
    return f"{stem}-{digest}"


def _commons_file(url: str) -> str:
    """The Commons file name in a thumbnail or original URL, else ``""``."""
    m = re.search(r"/wikipedia/commons/(?:thumb/)?[0-9a-f]/[0-9a-f]{2}/([^/?#]+)", url or "")
    return urllib.parse.unquote(m.group(1)) if m else ""


def _strip_tags(value: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", value or "")).split())


def _first_sentences(text: str, limit: int = 2) -> str:
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z])", " ".join((text or "").split()))
    return " ".join(parts[:limit]).strip()


def fetch_writer_profile(
    repo_root: Path,
    title: str,
    *,
    fetch: Fetcher = _http_get,
    cache_dir: Path | None = None,
) -> dict[str, Any] | None:
    """Wikipedia summary, article text and Commons portrait for *title*, cached.

    Returns ``None`` when the page is missing, is not about a writer, or the
    network is unavailable and nothing is cached.
    """
    cache_dir = cache_dir if cache_dir is not None else writers_cache_dir(repo_root)
    slug = _slug(title)
    meta_path = cache_dir / f"{slug}.json"
    try:
        cached = json.loads(meta_path.read_text(encoding="utf-8"))
        # A profile fetched while Wikipedia was busy (no article text) is
        # retried within the hour rather than kept for a month.
        ttl = CACHE_TTL_SECONDS if cached.get("complete") else _INCOMPLETE_TTL_SECONDS
        if time.time() - float(cached.get("fetched_at") or 0) < ttl:
            return cached
    except (OSError, ValueError, AttributeError):
        cached = None

    page = urllib.parse.quote(normalize_title(title).replace(" ", "_"), safe="")
    try:
        summary = json.loads(fetch(f"https://en.wikipedia.org/api/rest_v1/page/summary/{page}?redirect=true"))
    except Exception:
        return cached
    if not isinstance(summary, dict) or summary.get("type") not in ("standard", None):
        return None
    description = str(summary.get("description") or "")
    extract = str(summary.get("extract") or "")
    if not _WRITER_WORDS.search(description) and not _WRITER_WORDS.search(_first_sentences(extract, 1)):
        return None
    canonical = str(summary.get("title") or normalize_title(title))

    article = extract
    complete = False
    try:
        q = urllib.parse.urlencode({
            "action": "query", "prop": "extracts", "explaintext": "1", "redirects": "1",
            "format": "json", "formatversion": "2", "titles": canonical,
        })
        data = json.loads(fetch(f"https://en.wikipedia.org/w/api.php?{q}"))
        pages = data.get("query", {}).get("pages", []) if isinstance(data, dict) else []
        if pages and isinstance(pages[0], dict) and pages[0].get("extract"):
            article = str(pages[0]["extract"])
            complete = True
    except Exception:
        pass

    image: dict[str, str] | None = None
    thumb = summary.get("thumbnail") if isinstance(summary.get("thumbnail"), dict) else {}
    thumb_url = str(thumb.get("source") or "")
    file_name = _commons_file(thumb_url)
    if file_name:
        try:
            raw = fetch(thumb_url)
            ext = ".png" if thumb_url.lower().split("?")[0].endswith(".png") else ".jpg"
            cache_dir.mkdir(parents=True, exist_ok=True)
            (cache_dir / f"{slug}{ext}").write_bytes(raw)
            credit, license_name = "", ""
            try:
                q = urllib.parse.urlencode({
                    "action": "query", "prop": "imageinfo", "iiprop": "extmetadata",
                    "format": "json", "formatversion": "2", "titles": f"File:{file_name}",
                })
                info = json.loads(fetch(f"https://commons.wikimedia.org/w/api.php?{q}"))
                ipages = info.get("query", {}).get("pages", []) if isinstance(info, dict) else []
                ext_meta = (ipages[0].get("imageinfo") or [{}])[0].get("extmetadata", {}) if ipages else {}
                credit = _strip_tags(str((ext_meta.get("Artist") or {}).get("value") or ""))[:120]
                license_name = _strip_tags(str((ext_meta.get("LicenseShortName") or {}).get("value") or ""))[:60]
            except Exception:
                pass
            image = {
                "file": f"{slug}{ext}",
                "credit": credit,
                "license": license_name,
                "source_page": f"https://commons.wikimedia.org/wiki/File:{urllib.parse.quote(file_name.replace(' ', '_'))}",
            }
        except Exception:
            image = None

    content_urls = summary.get("content_urls") if isinstance(summary.get("content_urls"), dict) else {}
    desktop = content_urls.get("desktop") if isinstance(content_urls.get("desktop"), dict) else {}
    profile = {
        "title": canonical,
        "description": description,
        "extract": extract,
        "article": article[:400_000],
        "page_url": str(desktop.get("page") or f"https://en.wikipedia.org/wiki/{page}"),
        "image": image,
        "complete": complete,
        "fetched_at": time.time(),
    }
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = meta_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
    tmp.replace(meta_path)
    return profile


def writer_image_path(repo_root: Path, file_name: str, *, cache_dir: Path | None = None) -> Path | None:
    """The cached portrait called *file_name*, refusing anything outside the cache."""
    if not re.fullmatch(r"[a-z0-9-]+\.(?:jpg|png)", file_name or ""):
        return None
    base = cache_dir if cache_dir is not None else writers_cache_dir(repo_root)
    path = base / file_name
    return path if path.is_file() else None


FACT_LABELS = ("At the desk", "Off the page")


def build_writer_card(
    repo_root: Path,
    *,
    mood: str,
    days_away: int | None,
    suggestion: dict[str, Any] | None = None,
    exclude: set[str] | frozenset[str] = frozenset(),
    seed: str | None = None,
    fetch: Fetcher = _http_get,
    cache_dir: Path | None = None,
    image_route: str = "/api/reading-room/writer-image",
) -> dict[str, Any] | None:
    """The card to show: the agent's suggestion when it checks out, else a starter-list pick."""
    candidates: list[tuple[str, str, tuple[str, str], str]] = []  # (title, name, (habit, life), why)
    if isinstance(suggestion, dict):
        s_title = normalize_title(str(suggestion.get("wikipedia_title") or suggestion.get("name") or ""))
        if s_title and s_title.replace(" ", "_") not in exclude:
            listed = writer_by_title(s_title)
            habit = str(suggestion.get("habit") or suggestion.get("fact") or "")
            life = str(suggestion.get("life") or "")
            candidates.append((
                s_title,
                str(suggestion.get("name") or s_title),
                (habit or (listed.habit if listed else ""), life or (listed.life if listed else "")),
                " ".join(str(suggestion.get("why") or "").split()),
            ))
    tried: set[str] = set(exclude)
    for _ in range(3):
        pick = pick_writer(mood, seed=f"{seed or date.today().isoformat()}:{len(tried)}", exclude=tried)
        tried.add(pick.title)
        candidates.append((pick.title, pick.name, pick.facts, ""))

    for title, name, pair, why in candidates:
        profile = fetch_writer_profile(repo_root, title, fetch=fetch, cache_dir=cache_dir)
        if not profile:
            continue
        article = profile.get("article") or ""
        facts = [
            {"label": label, "text": " ".join(text.split())}
            for label, text in zip(FACT_LABELS, pair)
            if text and fact_is_grounded(text, article, name)
        ]
        checked = bool(facts)
        if not facts:
            intro = _first_sentences(str(profile.get("extract") or ""), 2)
            if not intro:
                continue
            facts = [{"label": "", "text": intro}]
        image = profile.get("image") if isinstance(profile.get("image"), dict) else None
        return {
            "title": profile["title"],
            "name": name or profile["title"],
            "description": profile.get("description") or "",
            "facts": facts,
            "facts_checked": checked,
            "why": why,
            "reason": reason_for(mood, days_away),
            "page_url": profile.get("page_url") or "",
            "image": {
                "url": f"{image_route}?file={image['file']}",
                "credit": image.get("credit") or "",
                "license": image.get("license") or "",
                "source_page": image.get("source_page") or "",
            } if image else None,
        }
    return None
