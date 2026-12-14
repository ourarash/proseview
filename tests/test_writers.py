"""From another writer's desk: picking, Wikipedia lookups and fact checks.

No test reaches the network: every fetch goes through a fake.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from proseview import writers as W

THUMB = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Toni_Morrison_2008.jpg/330px-Toni_Morrison_2008.jpg"
ARTICLE = (
    "Toni Morrison was an American novelist. While working as an editor at Random House "
    "and raising two sons, she wrote her first novel, The Bluest Eye, published in 1970."
)


def _fake_fetch(*, description="American novelist (1931–2019)", thumb=THUMB, article=ARTICLE, calls=None,
                extract="Toni Morrison was an American novelist. She won the Nobel Prize in Literature."):
    def fetch(url: str) -> bytes:
        if calls is not None:
            calls.append(url)
        if "/page/summary/" in url:
            return json.dumps({
                "type": "standard",
                "title": "Toni Morrison",
                "description": description,
                "extract": extract,
                "thumbnail": {"source": thumb} if thumb else {},
                "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Toni_Morrison"}},
            }).encode()
        if "en.wikipedia.org/w/api.php" in url:
            return json.dumps({"query": {"pages": [{"extract": article}]}}).encode()
        if "commons.wikimedia.org/w/api.php" in url:
            return json.dumps({"query": {"pages": [{"imageinfo": [{"extmetadata": {
                "Artist": {"value": '<a href="x">Angela Radulescu</a>'},
                "LicenseShortName": {"value": "CC BY-SA 2.0"},
            }}]}]}}).encode()
        if url == thumb:
            return b"\xff\xd8\xff fake jpeg"
        raise AssertionError(f"unexpected fetch {url}")
    return fetch


def test_fact_needs_names_or_numbers_that_the_article_contains():
    fact = "She wrote her first novel, The Bluest Eye, while working as an editor."
    assert W.fact_anchors(fact, "Toni Morrison") == ["bluest", "eye"]
    assert W.fact_is_grounded(fact, ARTICLE, "Toni Morrison")
    assert not W.fact_is_grounded("She wrote Beloved in a lighthouse in 1962.", ARTICLE, "Toni Morrison")
    # Nothing checkable is not the same as true.
    assert not W.fact_is_grounded("She wrote early in the morning.", ARTICLE, "Toni Morrison")


def test_starter_list_mixes_classic_and_contemporary_with_checkable_facts():
    eras = {w.era for w in W.WRITERS}
    assert eras == {"classic", "contemporary"}
    assert sum(w.era == "contemporary" for w in W.WRITERS) >= 15
    for writer in W.WRITERS:
        for fact in writer.facts:
            assert W.fact_anchors(fact, writer.name), (writer.title, fact)
        assert set(writer.moods) <= set(W._MOOD_REASONS), writer.title
    for mood in W._MOOD_REASONS:
        assert any(mood in w.moods for w in W.WRITERS), mood


def test_pick_is_stable_for_a_day_and_honours_exclusions():
    first = W.pick_writer("comeback", seed="2026-12-13")
    assert W.pick_writer("comeback", seed="2026-12-13") == first
    assert "comeback" in first.moods
    other = W.pick_writer("comeback", seed="2026-12-13", exclude={first.title})
    assert other.title != first.title


def test_mood_follows_time_away_and_scene_state():
    assert W.mood_for(10) == "comeback"
    assert W.mood_for(3) == "comeback"
    assert W.mood_for(0, "revision") == "rewrite"
    assert W.mood_for(0, "", 120) == "start"
    assert W.mood_for(0, "", 2000) == "steady"
    assert "8 days away" in W.reason_for("comeback", 8)


def test_profile_is_fetched_once_cached_and_credits_the_photo(tmp_path: Path):
    calls: list[str] = []
    profile = W.fetch_writer_profile(tmp_path, "Toni_Morrison", fetch=_fake_fetch(calls=calls))
    assert profile is not None
    assert profile["complete"] is True
    assert profile["image"]["credit"] == "Angela Radulescu"
    assert profile["image"]["license"] == "CC BY-SA 2.0"
    assert (W.writers_cache_dir(tmp_path) / profile["image"]["file"]).read_bytes().startswith(b"\xff\xd8")
    n = len(calls)
    assert W.fetch_writer_profile(tmp_path, "Toni_Morrison", fetch=_fake_fetch(calls=calls)) == profile
    assert len(calls) == n


def test_only_commons_images_and_only_writers(tmp_path: Path):
    local = "https://upload.wikimedia.org/wikipedia/en/a/ab/Nonfree.jpg"
    profile = W.fetch_writer_profile(tmp_path, "Toni_Morrison", fetch=_fake_fetch(thumb=local))
    assert profile is not None and profile["image"] is None
    assert W.fetch_writer_profile(tmp_path / "b", "Someone", fetch=_fake_fetch(
        description="American footballer", extract="Someone is an American footballer.")) is None


def test_card_uses_agent_fact_only_when_it_checks_out(tmp_path: Path):
    good = W.build_writer_card(
        tmp_path, mood="comeback", days_away=8, fetch=_fake_fetch(),
        suggestion={"name": "Toni Morrison", "wikipedia_title": "Toni Morrison", "why": "She wrote around a day job.",
                    "habit": "She wrote her first novel, The Bluest Eye, while working as an editor.",
                    "life": "She worked as an editor at Random House."},
    )
    assert good["facts_checked"] is True
    assert [f["label"] for f in good["facts"]] == ["At the desk", "Off the page"]
    assert "The Bluest Eye" in good["facts"][0]["text"]
    assert good["why"] == "She wrote around a day job."
    assert good["image"]["url"].startswith("/api/reentry/writer/image?file=")

    made_up = W.build_writer_card(
        tmp_path / "c", mood="comeback", days_away=8, fetch=_fake_fetch(),
        suggestion={"name": "Toni Morrison", "wikipedia_title": "Toni Morrison",
                    "habit": "She wrote Beloved in a lighthouse in 1962.",
                    "life": "She once sailed to Antarctica."},
    )
    assert made_up["facts_checked"] is False
    assert all("lighthouse" not in f["text"] and "Antarctica" not in f["text"] for f in made_up["facts"])
    assert made_up["facts"][0]["text"].startswith("Toni Morrison was an American novelist.")

    half = W.build_writer_card(
        tmp_path / "d", mood="comeback", days_away=8, fetch=_fake_fetch(),
        suggestion={"name": "Toni Morrison", "wikipedia_title": "Toni Morrison",
                    "habit": "She wrote her first novel, The Bluest Eye, while working as an editor.",
                    "life": "She once sailed to Antarctica."},
    )
    assert [f["label"] for f in half["facts"]] == ["At the desk"]


def test_card_is_none_when_wikipedia_is_unreachable(tmp_path: Path):
    def offline(url: str) -> bytes:
        raise OSError("offline")
    assert W.build_writer_card(tmp_path, mood="steady", days_away=0, fetch=offline) is None


@pytest.mark.parametrize("name", ["../server.json", "x.json", "a/b.jpg", "", "Toni.JPG"])
def test_image_path_refuses_anything_but_cached_portraits(tmp_path: Path, name: str):
    assert W.writer_image_path(tmp_path, name) is None
