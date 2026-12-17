# Proposal: Reading Room forums, filtered by source

**Status:** Implemented (2026-12-14)

**Scope:** Extend the Reading Room's Writing forums card from Writing Stack Exchange alone to several public writing forums.
- A row of source tabs picks one forum at a time; smaller chips below it choose a sort.
- The sort chips under it change to match what that forum supports.
- Writing Stack Exchange stays the default and keeps its current look: score box, tags, answer count and six sorts.

**Builds on what exists:**
- `_fetch_stackexchange_api_posts` and `refresh_forums` (`POST /api/reading-room/forums`).
- The `forum_sort` setting.
- The six sort chips in `_rrRenderForums`: Trending, Active, Week, Month, Newest, Top score.

**Constraints:**
- Standard library only, no new dependencies, no accounts and no keys.
- Every fetch goes through `safe_fetch_bytes` (SSRF checks, byte caps, `_https_client_context`).
- Network use is limited to the issue build and to a source or sort click. External responses share a ten-minute cache across builds, clicks and days (§6). Selection clicks still make a local POST to remember the choice.
- Off by default, as now (`forums_enabled`).

---

## 1. Why

Reddit refuses requests from anything that isn't a logged-in browser: every feed returned 403, 404 or 429, including the user's private feed link. A shared Reddit client ID was rejected, and a browser extension isn't worth the upkeep.

Writing Stack Exchange is good but quiet, at about one question every two days. Public writing forums add daily conversation, but each source offers different features:
- Stack Exchange has votes, answers, accepted answers, tags, and six sorts.
- XenForo forums have reply counts, a section name, and their latest ~20 threads.

Filtering by source keeps each source's full feature set. A merged view would reduce every source to what they all share.

## 2. Sources

All feeds were checked live on 2026-12-14. Ranked by return on effort for Proseview: value to novelists (relevance to fiction craft and publishing, activity, little noise) against the cost of adding and keeping the source.

Writing Stack Exchange is the default chip because it is already built and has the richest features. On return on effort it ranks third: it is quiet, and it is already paid for. The forums ahead of it add the most new conversation per line of code.

| # | Source | Links | Activity | Cost | Enabled by default |
|---|---|---|---|---|---|
| 1 | Writing Forums: Writing Discussion | [forum](https://www.writingforums.com/forums/writing-discussion.14/) · [feed](https://www.writingforums.com/forums/writing-discussion.14/index.rss) | Several a day | One feed | Yes |
| 2 | SFF Chronicles: General Writing Discussion | [forum](https://www.sffchronicles.com/forum/general-writing-discussion/) · [feed](https://www.sffchronicles.com/forum/general-writing-discussion/index.rss) | Every day or two | One feed | Yes |
| 3 | Writing Stack Exchange | [site](https://writing.stackexchange.com/questions) · [API](https://api.stackexchange.com/2.3/questions?site=writing&sort=hot) | About one every 2 days, deep archive | Built; needs quota guard | Yes, selected chip |
| 4 | SFF Chronicles: Publishing | [forum](https://www.sffchronicles.com/forum/publishing/) · [feed](https://www.sffchronicles.com/forum/publishing/index.rss) | A few a week; overlaps the news feeds | One feed | Yes |
| 5 | Writing Forums: Story Craft | [forum](https://www.writingforums.com/forums/story-craft.269/) · [feed](https://www.writingforums.com/forums/story-craft.269/index.rss) | A few a week; some off-topic | One feed | No |
| 6 | Worldbuilding Stack Exchange | [site](https://worldbuilding.stackexchange.com/questions) · [API](https://api.stackexchange.com/2.3/questions?site=worldbuilding&sort=hot) | Busy; fantasy and science fiction only | Shares the Stack Exchange code and quota | No |

Rejected:

| Source | Reason |
|---|---|
| [KBoards Writers' Cafe](https://www.kboards.com/forums/writers-cafe.60/) | Mostly ads and tool promos. |
| [Mastodon #amwriting](https://mastodon.social/tags/amwriting) | Mostly self-promotion. |
| [Tildes ~books](https://tildes.net/~books) | About reading, not writing. |
| [Literature Stack Exchange](https://literature.stackexchange.com/questions) | About reading, not writing. |
| [Lemmy c/writing](https://lemmy.world/c/writing) | Last post in July 2026. |
| [Absolute Write](https://forums.absolutewrite.com/) | Didn't respond. |
| Reddit | Blocks clients that aren't logged-in browsers (see §1). |

The two SFF Chronicles sections share one chip (§4.1). Sources 5 and 6 can be turned on in Settings.

## 3. What each source provides

| Field | Stack Exchange (API) | XenForo forum (RSS) |
|---|---|---|
| Title, link, author, date | Yes | Yes (`dc:creator`, `pubDate`) |
| Excerpt | `body` (`filter=withbody`), plain-texted | `content:encoded`, plain-texted |
| Replies | `answer_count` | `slash:comments` |
| Score | `score` | none |
| Solved | `accepted_answer_id` | none |
| Labels | `tags` | section name |
| History | Full archive | Latest ~20 threads per section |

## 4. Interface

The existing card stays where it is. Underlined source tabs sit above smaller sort chips:

```
WRITING FORUMS                                    Writing Stack Exchange ↗
[Writing Stack Exchange]  Writing Forums  SFF Chronicles  All
 Trending  Active  This week  This month  Newest  [Top score]
 ▲224  The "Rules" of Writing
       There are a lot of axioms that get tossed around in creative…
       technique · style · rules   26 answers · sjohnston · Dec 9      🔖
```

### 4.1 Source chips

- **Tabs:** `Stack Exchange · Writing Forums · SFF Chronicles · All` (plus `Worldbuilding` when enabled). Headers, tooltips and accessible labels retain full source names. Only enabled sources appear, and a source with sections (SFF Chronicles: General Writing Discussion and Publishing) is one chip.
- **Behavior:** a single choice, using the same pattern and keyboard handling as the story filter chips, with focus returning to the chosen chip after the list re-renders.
- **Header link:** follows the chip: "Writing Stack Exchange ↗", "SFF Chronicles ↗", and so on. Under All, one link per source.
- **Phones:** the row scrolls sideways in one line, with the chosen chip scrolled into view.

### 4.2 Sort chips per source

| Source | Sort chips | Default |
|---|---|---|
| Writing Stack Exchange | Trending · Active · This week · This month · Newest · Top score (as now) | Trending |
| Writing Forums, SFF Chronicles | Recently active · Most replies | Recently active |
| All | Balanced recent activity (no sort chips) | Activity |

- Forum RSS exposes last activity, not thread creation, and lifetime reply counts. Forums therefore have no Newest sort. Most replies means lifetime replies among recently active fetched threads, not replies received during the last 14 days. All also omits Newest because mixed sources cannot support it consistently.
- Each source remembers its own last sort. Coming back to Stack Exchange restores Top score if that was the last choice there.

### 4.3 Rows

- **Stack Exchange:** as in the screenshot today: score box, title, excerpt, up to 3 tags, answer count, author, date, Save. Add a ✓ after the answer count when an answer is accepted.
- **Forums:** a reply-count box (`💬 12`) in place of the score box, then title, excerpt, section name as the one label, author, date, Save.
- **All:** each row gets a small source badge (WS, WF, SC) before the title, and keeps its source's own box.

### 4.4 Defaults and memory

- **First run:** Writing Stack Exchange, Trending.
- **After that:** the last source and the last sort for each source are remembered across reloads and days. If your last view was Stack Exchange by Top score, that is what opens.

### 4.5 Empty and error states

- **Source failed:** "SFF Chronicles couldn’t update. Showing results from 2:10 PM." Keep last-good results and the forum link; do not put HTTP codes in the main message. Other sources remain usable. Keep the list height during loading and retain keyboard focus on the selected control.
- **No threads:** a source-appropriate empty message and link; only RSS views apply a 14-day activity window. Stack Exchange archive sorts retain older questions.
- **Stack Exchange quota low or in backoff** (§6): "Stack Exchange asked us to slow down. Showing the last results from 2:10 PM." The cached list stays visible.

## 5. Ordering

- **Stack Exchange:** the API's own order for each sort, as now. Negative scores are dropped, as now.
- **Forums, Recently active:** last activity (`pubDate`), newest first, over the last 14 days.
- **Forums, Most replies:** lifetime `slash:comments` among those recently active threads.
- **All:** fetch each enabled community using Stack Exchange `activity` or forum last activity, independently of remembered individual sorts. Round-robin by community, with sections combined first; this is a balanced mix, not a globally chronological list.
- **Everywhere:** duplicate URLs within results are dropped. Ongoing threads remain available across days; opening one marks it read.

## 6. Data and fetching

### 6.1 Settings

Replace the single `forum_sort` with three settings:

| Setting | Type | Default |
|---|---|---|
| `forum_sources` | list of enabled source IDs | §2's On rows |
| `forum_source` | the selected chip: a source ID or `all` | `writing_se` |
| `forum_sorts` | `{source_id: sort}` | `{"writing_se": "hot"}`, forums `activity` |

- **Migration:** an existing `forum_sort` becomes `forum_sorts["writing_se"]`.
- **Validation:** each sort is checked against its source's own list (§4.2). An unknown value falls back to that source's default.
- **Empty `forum_sources`:** means no forums, never all of them, as with feeds.

### 6.2 Fetching

- **Stack Exchange:** as now, `questions?site=writing&sort=<sort>&pagesize=15&filter=withbody`. Add `accepted_answer_id` to the mapped fields.
- **XenForo:** one feed request per section. `parse_feed` additionally reads `slash:comments` and `dc:creator`. Forum sorts are computed locally from the one fetch, so switching between them needs no network.
- **Issue build:** obtains every enabled feed/community. The selected Stack Exchange community uses its remembered sort; other Stack Exchange communities use `activity`. All obtains `activity` for every enabled community. Fresh cache entries avoid external requests.
- **Clicks:** `POST /api/reading-room/forums` grows to `{source, sort}`.
  - A Stack Exchange sort click fetches that sort unless a cached copy is under 10 minutes old.
  - A forum click fetches its feed under the same rule, then sorts locally.
  - The response updates today's issue cache, as `refresh_forums` does now.

### 6.3 Storage

A persistent `forums.json` stores per-feed/per-sort posts, successful fetch times, attempt times and errors. It also holds shared Stack Exchange quota/backoff state outside daily issues. Today’s issue receives the public community view:

```
forums.sources[source_id] = {
    posts_by_sort,   # posts for each sort already fetched
    fetched_at,      # per sort
    error,
}
forums.selected = {source, sort}
```

Every selection is remembered through a local POST. A cache entry attempted less than ten minutes ago avoids external requests; after that, the next click/build revalidates it. Forum sorts share one feed entry. Failed updates retain the last successful posts and timestamp; failures also have a ten-minute retry delay. GET only reads the cache.

### 6.4 Stack Exchange limits

- **Quota:** about 300 requests a day per IP without a key. Store `quota_remaining` from each response, and when it drops below 20, serve cached sorts only and probe again after 24 hours, so the guard cannot remain stuck forever.
- **Backoff:** obey the API's `backoff` field. Store it and send no request to the questions method, across sites and sorts, until it passes. Persist this deadline across issue/day changes.
- **Cost:** up to one request per enabled Stack Exchange community per required sort, subject to the shared ten-minute cache and throttle guards. RSS sections each share one cached fetch across local sorts.

## 7. Terms and attribution

- **Stack Exchange:** content is CC BY-SA. Show the author's name and link to the question, as rows already do.
- **Forums:** show title, author, link back and a short plain-text excerpt. Excerpts are capped at about 240 characters, as now.
- **AI:** forum threads stay out of the curator prompt and keep `canDiscuss: false` in v1 (see §10).

## 8. Plan

1. **Settings:**
   - `forum_sources`, `forum_source` and `forum_sorts`, migrating `forum_sort`.
   - Validation of each sort against its source.
   - Per-source switches in Settings › Reading Room, with forum links.
2. **Data:**
   - XenForo fetch with reply counts and authors, and the local sorts.
   - The per-source storage shape and the 10-minute click cache.
   - The quota and backoff gates.
   - `accepted_answer_id`.
3. **Endpoint:** `POST /api/reading-room/forums` takes `{source, sort}`, validates the pair, and returns that source's block.
4. **Interface:**
   - The source chip row and per-source sort chips, which remember their choice.
   - Forum rows with reply boxes, and source badges under All.
   - The header link that follows the chip.
   - Error, empty and backoff states; phone layout; focus handling.
5. **Tests** (§9).

Validation covers cache expiry/recovery, source isolation, remembered choices, balanced ordering, saved snapshots, keyboard focus and phone layout.

## 9. Tests

- **Unit:**
  - Migration from `forum_sort` to `forum_sorts`.
  - A sort invalid for its source falls back to that source's default.
  - An empty `forum_sources` list fetches nothing.
  - XenForo RSS maps to posts with replies, section and author.
  - Recently active and Most replies share one RSS fetch; no unsupported Newest control appears.
  - The All round-robin alternates sources.
  - The 10-minute cache skips repeat fetches.
  - Quota below 20 and an active backoff each serve cached results without a request.
  - One failing source leaves the others intact.
- **Server:**
  - `POST /forums` with `{source, sort}` updates the issue cache and the remembered choice.
  - A bad pair returns 400.
  - GET never fetches.
- **Browser:**
  - Stack Exchange is selected on first run with the current six chips.
  - Selecting Writing Forums shows Recently active and Most replies with reply boxes.
  - The last source and sort survive a reload.
  - Focus stays on the chosen chip.
  - The source row scrolls at 375 px with the chosen chip in view.

## 10. Decisions

1. **Discuss:** off for all forum threads in v1, including saved threads.
2. **List length:** five rows initially, with Show more / Show less up to fifteen cached results.
3. **Saved threads:** retain score/reply/accepted state as a dated snapshot, labelled with the save date. Saved forum links open the source instead of the article reader.
4. **Worldbuilding Stack Exchange:** available in Settings as an opt-in.
