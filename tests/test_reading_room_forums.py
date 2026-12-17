"""Forum integration: truthful sorts, last-good caches, limits and source isolation."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from proseview import reading_room as rr

NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)


def rss(*rows: tuple[str, int, int]) -> bytes:
    items = ''.join(
        f'<item><title>{title}</title><link>https://example.com/threads/{title}</link>'
        f'<guid>{title}</guid><pubDate>{(NOW - timedelta(hours=hours)).strftime("%a, %d %b %Y %H:%M:%S +0000")}</pubDate>'
        f'<dc:creator>A Writer</dc:creator><slash:comments>{replies}</slash:comments>'
        '<category>Writing Discussion</category><content:encoded><![CDATA[<p>Craft &amp; character.</p>]]></content:encoded></item>'
        for title, replies, hours in rows
    )
    return ('<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:slash="http://purl.org/rss/1.0/modules/slash/" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
            f'<channel>{items}</channel></rss>').encode()


def api(*, quota: int = 200, backoff: int = 0, site: str = 'writing', sort: str = 'hot') -> dict:
    return {'status': 200, 'body': json.dumps({
        'items': [{
            'question_id': 1, 'link': f'https://{site}.stackexchange.com/questions/1/{sort}',
            'title': f'{site} {sort}', 'body': '<p>How to revise a chapter?</p>',
            'score': 8, 'answer_count': 2, 'accepted_answer_id': 12,
            'creation_date': int((NOW - timedelta(days=20)).timestamp()),
            'last_activity_date': int(NOW.timestamp()), 'owner': {'display_name': 'A Writer'}, 'tags': ['pacing'],
        }], 'quota_remaining': quota, **({'backoff': backoff} if backoff else {}),
    }).encode()}


def test_forum_settings_migrate_and_validate(tmp_path: Path) -> None:
    rr._atomic_write_json(tmp_path / 'settings.json', {'forum_sort': 'votes'})
    settings = rr.load_settings(tmp_path)
    assert settings['forum_sorts']['writing_se'] == 'votes'
    assert settings['forum_source'] == 'writing_se'
    assert 'worldbuilding_se' not in settings['forum_sources']
    settings = rr.save_settings({'forum_sorts': {'writing_forums': 'creation'}, 'forum_source': 'writing_forums'}, tmp_path)
    assert settings['forum_sorts']['writing_forums'] == 'activity'
    settings = rr.save_settings({'forum_sources': ['sff_publishing']}, tmp_path)
    assert settings['forum_source'] == 'sff_chronicles'
    for updates in ({'forum_sources': ['unknown']}, {'forum_sources': 'writing_se'}, {'forum_source': 'unknown'}, {'forum_sorts': []}):
        with pytest.raises(ValueError):
            rr.save_settings(updates, tmp_path)


def test_rss_sorts_use_activity_and_lifetime_replies(tmp_path: Path) -> None:
    calls = []
    def fetch(url, **kw):
        calls.append(url)
        return {'status': 200, 'body': rss(('new-activity', 0, 1), ('old-busy', 14667, 2), ('stale', 15000, 400))}
    first = rr._fetch_forum_posts(enabled=True, forum_sources=['writing_forums'], state_dir=tmp_path, fetcher=fetch, now_dt=NOW)
    assert [p['title'] for p in first['posts']] == ['new-activity', 'old-busy']
    assert first['posts'][0]['reply_count'] == 0
    post = first['posts'][1]
    assert post['published_at'] == '' and post['last_activity_at']
    assert post['author'] == 'A Writer' and post['section'] == 'Writing Discussion'
    assert post['summary'] == 'Craft & character.'
    second = rr._fetch_forum_posts(enabled=True, forum_source='writing_forums', forum_sources=['writing_forums'],
        forum_sorts={'writing_forums': 'replies'}, state_dir=tmp_path, fetcher=fetch, now_dt=NOW + timedelta(minutes=1))
    assert [p['title'] for p in second['posts']] == ['old-busy', 'new-activity']
    assert len(calls) == 1
    assert rr.forum_sort_options('writing_forums') == ('activity', 'replies')
    with pytest.raises(ValueError):
        rr.normalize_forum_sort('creation', 'writing_forums')


def test_all_fetches_activity_balances_communities_and_isolates_sections(tmp_path: Path) -> None:
    calls = []
    def fetch(url, **kw):
        calls.append(url)
        if 'api.stackexchange' in url:
            query = parse_qs(urlsplit(url).query)
            return api(site=query['site'][0], sort=query['sort'][0])
        if 'publishing' in url:
            return {'status': 200, 'body': rss(('publishing', 3, 1))}
        if 'sffchronicles' in url:
            return {'status': 200, 'body': rss(('sff', 2, 1))}
        return {'status': 200, 'body': rss(('wf', 1, 1), ('wf-two', 5, 2))}
    ids = list(rr.DEFAULT_FORUM_SOURCES) + ['worldbuilding_se']
    block = rr._fetch_forum_posts(enabled=True, forum_source='all', forum_sources=ids,
        forum_sorts={'writing_se': 'votes'}, state_dir=tmp_path, fetcher=fetch, now_dt=NOW)
    assert [p['source_id'] for p in block['posts'][:4]] == ['writing_se', 'writing_forums', 'sff_chronicles', 'worldbuilding_se']
    assert all('sort=activity' in url for url in calls if 'api.stackexchange' in url)
    assert len(calls) == 5
    assert block['sorts']['writing_se'] == 'votes'  # All does not overwrite individual memory.
    trimmed = rr._fetch_forum_posts(enabled=True, forum_source='sff_chronicles', forum_sources=['sff_publishing'], state_dir=tmp_path, cached_only=True, now_dt=NOW)
    assert [p['title'] for p in trimmed['posts']] == ['publishing']
    assert len(calls) == 5
    empty = rr._fetch_forum_posts(enabled=True, forum_sources=[], forum_source='all', state_dir=tmp_path, fetcher=fetch, fetch_all=True, now_dt=NOW)
    assert empty['posts'] == [] and empty['available_sources'] == [] and len(calls) == 5


def test_cache_expiry_failure_fallback_and_recovery(tmp_path: Path) -> None:
    calls = []
    fail = False
    def fetch(url, **kw):
        calls.append(url)
        return {'status': 503, 'body': b''} if fail else api()
    def load(minutes):
        return rr._fetch_forum_posts(enabled=True, forum_sources=['writing_se'], state_dir=tmp_path, fetcher=fetch, now_dt=NOW + timedelta(minutes=minutes))
    initial = load(0)
    assert initial['posts'][0]['accepted'] and initial['posts'][0]['answer_count'] == 2
    assert load(9)['posts'] == initial['posts'] and len(calls) == 1
    fail = True
    failed = load(10)
    assert failed['posts'] == initial['posts'] and failed['errors'] and failed['fetched_at'] == initial['fetched_at']
    load(11)
    assert len(calls) == 2
    fail = False
    recovered = load(20)
    assert not recovered['errors'] and recovered['fetched_at'] != initial['fetched_at'] and len(calls) == 3


@pytest.mark.parametrize('limit', ['quota', 'backoff'])
def test_stackexchange_gates_cross_sorts_sites_and_days_then_recover(tmp_path: Path, limit: str) -> None:
    calls = []
    start = NOW.replace(hour=23, minute=55)
    def fetch(url, **kw):
        calls.append(url)
        return api(quota=19 if len(calls) == 1 and limit == 'quota' else 200,
                   backoff=900 if len(calls) == 1 and limit == 'backoff' else 0)
    args = dict(enabled=True, forum_sources=['writing_se', 'worldbuilding_se'], state_dir=tmp_path, fetcher=fetch)
    rr._fetch_forum_posts(**args, now_dt=start)
    blocked = rr._fetch_forum_posts(**args, forum_source='worldbuilding_se', now_dt=start + timedelta(minutes=11))
    assert len(calls) == 1 and blocked['errors']
    blocked = rr._fetch_forum_posts(**args, forum_sorts={'writing_se': 'votes'}, now_dt=start + timedelta(minutes=12))
    assert len(calls) == 1 and blocked['errors']
    later = start + (timedelta(days=1, minutes=1) if limit == 'quota' else timedelta(minutes=16))
    recovered = rr._fetch_forum_posts(**args, forum_source='worldbuilding_se', now_dt=later)
    assert len(calls) == 2 and not recovered['errors'] and recovered['posts']


def test_refresh_validates_pairs_remembers_sorts_and_saves_snapshots(tmp_path: Path, monkeypatch) -> None:
    rr.save_settings({'forums_enabled': True, 'forum_sources': ['writing_se', 'writing_forums']}, tmp_path)
    rr._atomic_write_json(tmp_path / 'issues' / f'{NOW.date()}.json', {'date': str(NOW.date()), 'companions_attempted': True})
    calls = []
    def fetch(url, **kw):
        calls.append(url)
        return api() if 'api.stackexchange' in url else {'status': 200, 'body': rss(('thread', 12, 0))}
    code, result = rr.refresh_forums('votes', source='writing_se', state_dir=tmp_path, fetcher=fetch, now_dt=NOW)
    assert code == 200
    post = result['forums']['posts'][0]
    rr.refresh_forums('replies', source='writing_forums', state_dir=tmp_path, fetcher=fetch, now_dt=NOW)
    assert rr.load_settings(tmp_path)['forum_sorts']['writing_se'] == 'votes'
    assert rr.load_settings(tmp_path)['forum_source'] == 'writing_forums'
    # Can save a thread after changing source, even without a current issue.
    saved = rr.toggle_saved_item(post['id'], save=True, state_dir=tmp_path)['items'][0]
    assert saved['kind'] == 'forum' and saved['score'] == 8 and saved['accepted'] and saved['saved_at']
    for source, sort in [('writing_forums', 'creation'), ('unknown', 'hot'), ('worldbuilding_se', 'hot')]:
        with pytest.raises(ValueError):
            rr.refresh_forums(sort, source=source, state_dir=tmp_path, fetcher=fetch, now_dt=NOW)
    monkeypatch.setattr(rr, 'safe_fetch_bytes', lambda *a, **kw: pytest.fail('GET must not fetch'))
    state = rr.get_issue_state(state_dir=tmp_path, static=True, now_dt=NOW)
    assert state['issue']['forums']['source'] == 'writing_forums'
    assert state['issue']['forums']['posts'][0]['reply_count'] == 12
    assert len(calls) == 2
    rr.save_settings({'forums_enabled': False}, tmp_path)
    code, _ = rr.refresh_forums(state_dir=tmp_path, fetcher=fetch, now_dt=NOW)
    assert code == 400 and len(calls) == 2
    code, _ = rr.refresh_forums(locked=True, state_dir=tmp_path, fetcher=fetch, now_dt=NOW)
    assert code == 423 and len(calls) == 2


def test_partial_failure_url_deduplication_and_next_day_continuity(tmp_path: Path) -> None:
    calls = []
    def fetch(url, **kw):
        calls.append(url)
        if 'api.stackexchange' in url:
            return {'status': 503, 'body': b''}
        rows = [('shared', 1, 0)]
        if 'sffchronicles' in url:
            rows.append(('sff-only', 2, 1))
        return {'status': 200, 'body': rss(*rows)}
    args = dict(enabled=True, forum_source='all', forum_sources=list(rr.DEFAULT_FORUM_SOURCES), state_dir=tmp_path)
    block = rr._fetch_forum_posts(**args, fetcher=fetch, now_dt=NOW)
    assert set(block['errors']) == {'writing_se'}
    assert [p['title'] for p in block['posts']] == ['shared', 'sff-only']
    later = rr._fetch_forum_posts(**args, cached_only=True, now_dt=NOW + timedelta(days=1))
    assert later['posts'] == block['posts'] and len(calls) == 4
