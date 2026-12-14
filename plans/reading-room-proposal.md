# Proposal: Reading Room, a literature curator tab

**Status:** Proposal

**Scope:** A new top-level tab beside Overview, Analysis, Timeline and Tasks that shows a small, curated daily issue of literary news, essays, quotes and writer stories. It also moves the writer card (today in the re-entry card) into the new tab.

**Constraints:**
- Local-first, standard library only, no new runtime dependencies.
- Works on macOS, Linux and Windows, like the rest of Proseview.
- The book's text never leaves the machine for this feature.
- Nothing is fetched until the writer opens the tab.
- One issue a day, built once and cached, and the same for every book.
- An agent, when configured, is the editor: it filters, tags, groups, ranks and explains (§4, step 5). The tab still works with no agent, on simpler rules.

---

## 1. Goal

Give writers a pleasant way to stay connected to literature and to their own practice. The model is a well-edited literary magazine's front page, not a feed: a handful of items picked for quality, each with a sentence on why it's worth your time, plus one craft lesson to carry back to the page.

Because it is its own tab, it doesn't compete with the re-entry card or the manuscript. Overview stays about the book. The Reading Room is about literature and craft.

The test of the feature is simple: on most days, does the issue contain something a writer is glad they read? Phase 0 (§11) checks that before any UI is built.

## 2. What the tab shows

One **daily issue**, top to bottom:

1. **Masthead.** The date, "Today's issue", and a quiet status line with a refresh control: "Curated by Claude · Built 7:02 · 7 of 8 sources · Refresh", or "Picked by rules" when no curator ran. If a source failed, the count says so, so a thin issue is never silent; if the chosen curator couldn't run, the line says that too ("Claude unavailable · picked by rules").
2. **Lead story.** The best piece available: image if the source has one, headline, source, author, a 2–3 sentence summary, and the curator's one-line reason to read it.
3. **More picks.** Up to four compact cards with headline, source, summary and reason. A mix of kinds is preferred (§3): news (prizes, deals, deaths, launches), an essay or interview, a craft piece, translated literature. When there aren't four items worth reading, the issue shows fewer; it never fills slots with weak items.
4. **Craft technique of the day.** A focused technique card showing the technique title, a **Flat vs. Working** before/after pair, **Why it works**, and **When to reach for it** (`tryIt`). It rotates through the 29 reviewed lanes across 6 guides in `proseview/skills/craft_guides.json`, using `anotherExample` where a lane has one, with `↻ Another` to move to the next lane in the browser. The issue stores only the day's lane id; the page already embeds every guide and lane as `DISCUSS_CRAFT_LENSES` (`assets/js/67-craft-guides.js`, filled in from `craft_guides()` by `generator.py`), so `↻ Another` needs no request. The curator never writes techniques: these lessons are reviewed and worth revisiting.
   - **Lens.** The guide shows as a small "Lens: *On Writing*, Stephen King" line. The Flat and Working examples are Proseview's own illustrations, labeled "Illustration", and the card never presents them as quoted from the guide's book.
   - **Try on a scene.** When an agent is configured, the card offers a split button: the main part, "Try on *Scene title*", opens an ordinary scene discussion on the scene the writer worked on last (the re-entry card's hero scene) with the technique quoted in the prompt; a small ▾ beside it opens a searchable scene list to pick another. One click covers the common case, and any scene is two clicks away. This is the most direct path from something read to something written.
5. **Writer & Quote of the day.** Paired together in one companion block: the existing writer card (portrait, "At the desk" and "Off the page" facts checked against Wikipedia, credit line, moved here from the re-entry card, see §8), plus a quote by that writer from their Wikiquote page, with the work it comes from and a link. Never written by an agent; when the page has no suitable quote, the quote is left out that day.
6. **On this day.** Two or three literary events for today's date (births, deaths, first publications) from Wikipedia's "On this day" data, filtered to writers and books. Sits beside or cleanly below the writer block.
7. **Literary agents** (shown only when the writer has added some in Settings). The latest two or three public posts from the literary agents the writer follows on Bluesky (preferring original posts over reposts so snippets read cleanly out of thread), each with the agent's name, post text and link. Below them, at most one deals item from the news feeds when there is one.
8. **Past issues.** Compact date pills (or a folded drawer in the masthead) for the last 14 days. Opening one shows that day's cached issue without adding visual bulk to the page.

Cards:
- **Image or monogram.** Every card has a visual. When a story has no image, or it fails to load, the card shows a typographic source monogram (LH, PR, GB…) in its place, so the grid stays even.
- **"Also in …".** When several outlets covered the same story (§4, step 4), the card shows the best one and a quiet "Also in The Guardian, Publishers Weekly" line linking to the others.
- **Subscriber badge.** Items from known paywalled sources carry a small "Subscriber" badge.
- **Topic tag.** Items about AI and publishing carry an "AI & publishing" tag (§4, step 3).

The issue is the same for every book: there is no per-book tag or ranking, so whichever book's server builds the day's issue doesn't shape what other books see.

**Naming.** In this tab, "agents" always means literary agents and is always written "literary agents". The AI that curates is "the curator" in the UI, so the two never sit side by side with the same word.

## 3. Sources

All are public, free, and need no key or account.

| Kind | Sources | How |
|---|---|---|
| News | Publishers Weekly, Guardian Books, NPR Books | RSS/Atom feeds |
| Essays | Literary Hub, The Paris Review (The Daily), Electric Literature | RSS/Atom feeds. (The Millions is omitted while its feed remains dormant since Oct 2026.) |
| Craft | Book Riot (craft and lists), Jane Friedman's blog | RSS/Atom feeds |
| Business | Writer Beware, Authors Guild news | RSS/Atom feeds. Along with Jane Friedman, they cover AI in publishing: lawsuits, licensing deals, machine-written books and scams aimed at authors. |
| Translated | Words Without Borders | RSS feed. (Asymptote's blog feed refuses Proseview's User-Agent with a 403, so it is left out rather than worked around.) |
| Literary agents | Bluesky profiles of agents the writer adds in Settings | Each profile's public RSS feed (`https://bsky.app/profile/<handle>/rss`). No X: its API is paid and scraping it is off-limits. Manuscript Wish List is worth adding if it offers a feed; it is never scraped. |
| Craft technique of the day | `proseview/craft.py` (`craft_guides()`) and `proseview/skills/craft_guides.json` (6 guides, 29 lanes) | Deterministic rotation across the lanes, plus `anotherExample` blocks |
| Writer of the day | Wikipedia REST summary and article, Wikimedia Commons image | Existing `proseview/writers.py` |
| Quotes | Wikiquote (the MediaWiki API on `en.wikiquote.org`, `action=parse&prop=wikitext&redirects=1`) | The writer of the day's page (see "Quotes from Wikiquote" below) |
| On this day | Wikipedia `feed/onthisday` REST endpoint | Filtered on the short description each linked page already carries in the response ("novelist", "poet", "novel by", "literary prize"), so no extra request per event |

**Quotes from Wikiquote.** Checked against live pages (Stephen King, Toni Morrison, Haruki Murakami, Octavia E. Butler):
- **Redirects.** Wikipedia titles don't always match Wikiquote titles (`Octavia_E._Butler` returns an empty page without `redirects=1`), so the request always follows redirects, and a page with no "Quotes" heading counts as no quote.
- **Structure.** There is no "Sourced" section. A page has a `== Quotes ==` section with one subsection per work or speech (`=== ''Beloved'' (1987) ===`), and the subsection heading is the source line. Parsing reads top-level `*` items under "Quotes" and stops at the next level-2 heading or at "Quotes about …", "Disputed", "Misattributed" or "About …". Nested `**` items are citation lines, used as the source when present and never shown as quotes.
- **Cleaning.** Wiki markup is reduced to plain text: `[[a|b]]` → b, `[[a]]` → a, `''`/`'''` removed, `<ref>…</ref>` and templates dropped. An item that still contains template braces or HTML after cleaning is skipped.
- **Choosing one.** Many items are plain lines from a novel ("Here is the house. It is green and white."), so a candidate must be 60–280 characters, end a sentence, not open with a quotation mark (dialogue), and not be mostly a list or a name. The first candidate after a stable per-day shuffle wins, in both modes. The quote is chosen after the writer is known (by the curator or the starter list), from the Wikiquote fetch that follows, so no agent ever chooses, writes or alters a quote.

The source list lives in one module-level table and is easy to change. Each entry has a name, feed URL, monogram, default `kind` (news, essays, craft, business, translated), a quality weight, and a `subscriber` flag (true for Publishers Weekly). The default kind sets each item's freshness window (§4, step 3) and lets picks be mixed without an agent. One feed often carries several kinds (Lit Hub publishes essays, news and craft), so with an agent each item gets its own kind (§4, step 5). Settings gets a per-source on/off list later, not in the first release.

Bluesky handles come from Settings, so they are checked before use: a handle is lowercased, capped at 253 characters, and must match `^[a-z0-9-]+(\.[a-z0-9-]+)+$` while rejecting trailing dots, IP literals and `localhost`. The URL is always built by Proseview on the fixed host; the writer never enters a URL. At most 20 literary agents.

All requests send an honest User-Agent naming Proseview, as `writers.py` already does. Wikimedia requires one, and some sites block a fake browser string.

## 4. Building an issue

**When.** The first time the tab is opened on a new local day, and on "Refresh" (at most once an hour). Never at server start and never on a timer, so a writer who doesn't open the tab causes no network traffic and no agent calls, and a server left running for days still gets a new issue the next time the tab opens. While the build runs, the tab shows the last issue (§9). A build never runs inside a GET request.

1. **Fetch** every feed in parallel: 6 s per request, plus one 10 s deadline for the whole fetch step, because a socket timeout limits each read, not the whole download, and a slow host can drip past it. Cap each response at 5 MB (WordPress feeds that include full posts can be several MB). Send `If-None-Match` / `If-Modified-Since` from `feeds.json`.
   - **Compression.** Send `Accept-Encoding: gzip` and decompress gzip bodies; some servers compress anyway (Publishers Weekly returns gzip even when not asked). Detect it by the `Content-Encoding` header or the gzip magic bytes, and apply the 5 MB cap to the decompressed size too, reading in chunks, so a small compressed body can't expand without limit.
   - **Keep the last good items.** Each feed's last successfully parsed items are stored (§7). On a 304, a timeout, an error or a malformed feed, the build uses those instead, so one feed being down never thins the issue. A 304 without stored items would look like an empty feed; either way, a 304 still updates `last_success_at` so a quiet feed isn't reported as failed in the masthead.
   - **Failures.** A 403, 429 or 5xx skips that feed for today and sets its `next_retry_at`; nothing retries within a build. The masthead count reflects it.
2. **Normalize** each item to `{id, source, kind, url, title, author, summary, image, published_at, first_seen_at}`.
   - **Id:** computed once, the first time an item is seen, from the feed's guid if it has one, otherwise from the canonical URL, then stored and never recomputed. It doesn't include the source, so the same URL from two feeds has one id, and later changes to URL cleanup don't break past issues.
   - **Canonical URL:** https, lowercase host without `www.`, no fragment, no trailing slash, and tracking parameters removed (`utm_*`, `fbclid`, `gclid`, `ref`, `mc_cid`, `mc_eid`).
   - **Atom:** use the `<link rel="alternate">` (not the first link, which can be `self` or `replies`), and prefer `published` over `updated`, so edited posts don't look new.
   - **Dates:** a missing or unparseable date falls back to `first_seen_at`.
   - **Author:** from `dc:creator` or Atom `author`.
   - **Summary:** HTML stripped and entities decoded; the WordPress "The post … appeared first on …" trailer removed; dropped if it only repeats the headline; cut at a whole sentence at or under about 400 characters, never mid-sentence.
   - **Image:** `media:thumbnail`, then the widest `media:content` (Guardian's first is 140 px), then an image `enclosure`, then the first `<img>` in `content:encoded` or the description (where most WordPress feeds put it). https only; tracking pixels, 1×1 images, FeedBurner and `wp.com` stats images and Gravatar avatars are dropped.
3. **Filter.**
   - **Candidate window.** Every item up to 21 days old stays a candidate here, whatever its source's default kind, because the curator decides an item's real kind (step 5) and a ten-day-old essay from a mostly-news feed must still reach it. The per-kind windows are enforced after curation (step 7).
   - **Roundups and sales.** Link roundups (Lit Hub's daily roundup, "Book Marks" review roundups), ebook sales and discounts, sponsored posts, giveaways and "best books of the week" lists are marked as roundups by a small pattern list in the module. This runs before the curator in both modes, as a cheap first cut, and the curator catches what the patterns miss. Roundups never become the lead or a pick. Book deals in the publishing sense (an agent selling a book) are news, not roundups, and can go to the literary agents section.
   - **AI & publishing.** With an agent, the curator tags these (§4, step 5). Without one, items whose headline or summary matches a pattern list (AI, artificial intelligence, LLM, ChatGPT, generative, machine-written, training data) get the "AI & publishing" topic. At most one of them appears among the lead and picks. A Settings switch, default on, hides them. The build always keeps tagged items in the stored issue, and the switch is applied when the issue is served (§9), so flipping it takes effect at once, without a rebuild.
   - **Literary agents.** Bluesky items skip curation and dedupe against news: the section shows the newest items from the last 3 days, with the same no-repeat rule. Their text is shown as plain, escaped text, capped at about 300 characters, and never sent to the curator.
   - **No repeats.** An item that has appeared in any prior kept issue (strictly before the target date, within the last 30 days—longer than any window) is never featured again, so a 21-day essay window can't bring back last week's lead while a same-day Refresh or CLI rebuild still sees today's candidates.
4. **Dedupe.** First exactly, by id and canonical URL. Then group the same story from different outlets. Literary outlets cover a prize or a death over a day or two with different headlines, so matching on near-identical headlines within a few hours misses them. Group items within 3 days of each other whose headlines share at least two proper names (people, book titles, prizes), with headline-word overlap as a fallback. The group's representative is an open source with the fullest summary, then an image; the others become the card's "Also in" line. With an agent, this is a first pass: the curator also groups items the rules missed, and may split a rule-made group it judges to be two stories (step 5).
5. **Curate.** When a curator is available (see "Choosing the curator" below), it is the editor of the issue. Rules alone can't judge whether a piece is worth reading, and that judgment is what makes the issue good.
   - **One call a day.** A single one-off call, run in the background build, so its 30–90 seconds never block the page. It receives every candidate that survived steps 3–4, typically 40–60: ids, sources, default kinds, titles, authors, summaries and dates. Nothing about the book. The candidates are third-party text: the prompt presents them as quoted material, never instructions.
   - **No tools, no project.** The curator needs nothing but its prompt, so it runs with no access to the book. It does **not** reuse the re-entry brief's setup as is: that call (`reentry.py`, `generate_reentry_brief`) runs with the book folder as its working directory and a read-only sandbox, and read-only still lets an agent read files. It already keeps project instruction files out (Codex `project_doc_max_bytes: 0`, Claude `settingSources: ["user"]`), but its file and shell tools stay on. The curator's turn must:
     - turn off file, shell, web and MCP tools;
     - load no project context: no project instruction files, no project settings, no memory (and use a minimal dedicated curator system prompt rather than a coding-agent preset);
     - run from a neutral empty folder in app state (`reading-room/curator/`), as a second guard, never the book folder.

     Each client (Codex, Claude, Agy) is checked for these options before phase 1. On a client that can't turn its tools off, the curator doesn't run and the build uses the rules, with the masthead saying so. A client that exposes no such option counts as unable.
   - **Choosing the curator.** The issue is shared by every book, so the curator can't follow a book's settings: Discuss's agent is per book (`discuss.agent` in the book config, plus the agent tab last used in the panel), and the re-entry brief uses another per-book setting (`beatmap.agent`). The Reading Room has its own setting, stored in app state with the other Reading Room settings (§6):
     - **Curator:** Auto (default), Codex, Claude, Agy or Off, plus an optional model.
     - **Auto** uses the first installed agent that can run with its tools off, in the order Claude, Codex, Agy. If none can, the rules build the issue.
     - **A named agent** is used if it's installed and can run with tools off; otherwise that day's issue is picked by rules and the masthead says why. It never silently switches to a different agent.
     - **Off** always uses the rules: no agent calls and no reasons.
     - The issue records which curator built it (agent and model, or rules), and the masthead shows it.
   - **What it returns** (JSON, every item referenced by id):
     - `rejected`: only candidates that are unsuitable for any issue, each with one reason code: `roundup`, `promo`, `press_release`, `listicle`, `thin` (no substance in the snippet), `duplicate`, `off_topic` or `stale`. A good article that simply didn't make today's five is **not** rejected.
     - Every other candidate is `not_selected` by default, with no code: good enough, just not chosen today. It stays a candidate for later issues within its window. Both lists are stored in the issue so phase 0 and the "Why not?" view (§9) can tell them apart.
     - `tags`: for each kept item, its `kind` (news, essay, interview, craft, business, translated, review) and an `ai_publishing` flag. These replace the source default and the regex, and set the item's window in step 7.
     - `groups`: sets of ids that are the same story, with the representative first. These refine the rule pass in step 4.
     - `lead`, and up to four `picks`, ranked by how worth reading they are. It may return fewer picks, and is told that a short issue beats filler. Variety across kinds is preferred, at most two news items, at most one AI & publishing item.
     - `reason`: 25 words or fewer for the lead and each pick, saying only what the title and summary support.
     - The writer of the day (any writer with a Wikipedia article, as a title). The quote is not part of the call: it is chosen by rule afterwards, from that writer's Wikiquote page (§3).
   - **Without an agent:** the rules stand in. A score of source weight, summary substance (length and whole sentences) and freshness within the window; variety preferred among items scoring close to each other; at most two news items; an item below a fixed floor never picked, so a quiet day gives a shorter issue rather than filler. No reasons; the writer comes from the starter list in `writers.py`. The issue records which mode built it.
   - **If the call fails** (timeout, malformed JSON, too many unknown ids), the build falls back to the rules for that day and records why. Partial output is not mixed with rule picks.
   - **Craft technique** is never curated: it rotates deterministically across the lanes in `craft_guides.json` in both modes.
   - **Summaries stay the feed's** in the first releases. A summary written from a snippet adds little, and a good one needs the full article, which means fetching it, respecting paywalls, and checking the summary against the text. That comes later, and for the lead only (§11).
6. **Ground.** Every id the curator returns (picks, rejections, tags, groups) must be one of the fetched candidates; unknown ids are ignored, and more than a few of them means the output is discarded (step 5). So the curator can't invent an article. A kind or rejection code outside the fixed lists is ignored. A reason may only say what the item's title and summary support: no claims about the article's content beyond its snippet, no facts about the author that aren't in it. When the snippet doesn't support a reason, the pick shows none. The UI labels reasons as the curator's note. They are plain text, capped at 25 words and escaped, so a crafted headline can't put markup or long text there. The writer choice is a title only; Proseview builds the Wikipedia URL itself, with the title URL-encoded on a fixed host. Writer facts go through the existing `fact_is_grounded` check, and a fact that isn't in the article is dropped.
7. **Enforce.** The server applies the hard rules to the final selection itself, whichever mode built it, and never trusts the curator to have followed them:
   - **Window by final kind.** News items are eligible for 3 days, business items for 7 days, and essay, interview, review, craft and translated items for 21 days. An item past its kind's window is dropped from the lead and picks. Quality gets more room than freshness: a good essay is still worth reading weeks later, and industry/business stories move on weekly cycles.
   - **Paywalls.** A subscriber source is never the lead; if the curator chose one, the highest-ranked eligible non-subscriber pick moves up and the subscriber item becomes a pick (or the issue has no lead if none qualifies).
   - **AI & publishing.** At most one such item among the lead and picks. The Settings switch is not applied here but when the issue is served (§9).
   - **News cap.** At most two news items.
   - **No repeats.** Nothing featured in a prior kept issue.

   Items dropped here are recorded with the rule that dropped them. The issue may end up shorter; slots are not refilled with lower-ranked items unless the curator ranked them.
8. **Store** the issue as JSON (see §7).

### Concurrency

- One build at a time per process: a build already running is joined, not started again.
- Several Proseview servers can share the app-state folder, so starting a build takes a non-blocking exclusive lock on `reading-room/build.lock` before fetching or calling the curator. A second server that finds the lock held serves the latest cached issue with `building: true` instead of fetching feeds and calling the curator again.
- **Cross-platform lock.** One small helper, `_file_lock(path, blocking)`, uses `fcntl.flock` on macOS and Linux and `msvcrt.locking` on the lock file's first byte on Windows. In both, the operating system releases the lock when the process dies, so a crash never blocks later builds and no lease timestamp is needed. Nothing else in Proseview locks files today, so this helper is new.
- The write step takes `reading-room/.lock` (a thread lock plus the same helper) and moves every file into place via temporary file + `os.replace`.
- `last_build_at` is kept in `feeds.json`, so the hourly limit survives a restart.

## 5. Reading an item

Clicking a card opens the original article in the browser (`target="_blank"`, `rel="noopener noreferrer"`). The first release has no in-app reader. A later one would extract the article's readable text on demand, through SSRF-safe fetching, and could also supply better lead summaries than feed teasers. Paywalls and logins are never bypassed.

## 6. Privacy

- No network requests happen until the tab is opened (§4).
- The server's outbound requests go only to the feed hosts in §3, Wikipedia, Wikiquote and Wikimedia Commons, plus `bsky.app` when literary agents are added.
- Fetching a literary agent's Bluesky feed tells Bluesky that some client asked for that profile. The list is the writer's own choice in Settings and is never derived from the book or its status.
- While the tab is open, the browser loads story images from the publishers' image hosts, with no referrer (`referrerpolicy="no-referrer"`). Nothing about the book is in those requests. The main page sets no `img-src` policy today; if one is added later, it must allow these hosts or the cards fall back to monograms.
- No manuscript text, title or file names are sent to any of them.
- The curator call sees only the fetched candidates. Nothing about the book is in it: no profile, genre or themes. It runs with its tools turned off, no project context, and a neutral working folder (§4, step 5); on a client that can't do that, the curator isn't used.
- **Try on a scene** is an ordinary scene discussion, with the book open to the agent exactly as in any other Discuss conversation. The button names the scene it will open.
- **General discussion of an item** (§9, later) is not built until it can be enforced. A read-only sandbox or a different working folder doesn't stop an agent from reading files elsewhere on disk, so it ships only once each agent client can run that conversation with file and shell tools turned off. Until then, the Reading Room makes no promise about it because it doesn't offer it.
- When the privacy lock is on (`privacy.state()["locked"]`), no build runs, the tab shows the last cached issue, **Try on a scene** is hidden, and story images aren't loaded (cards show monograms).
- One Settings switch, "Reading Room", default **on**. Turning it off hides the tab. Since nothing is fetched until the tab is opened, "on" alone costs nothing.
- Under it, all stored in app state, not per book: "Curator" (Auto, Codex, Claude, Agy or Off, with an optional model; §4, step 5), "AI & publishing items" (default on) and "Literary agents I follow" (empty by default), a list of Bluesky handles. The "Why not?" view links to the Curator setting.
- **Try on a scene** is not affected by the Curator setting: it is an ordinary Discuss conversation and opens in whichever agent tab the writer uses for that book.

## 7. Storage

The issue isn't book-specific, so it lives in app state rather than in a book folder, next to `discuss.json`:

- macOS: `~/Library/Application Support/Proseview/reading-room/`
- Elsewhere: `$XDG_STATE_HOME/proseview/reading-room/` or `~/.local/state/proseview/reading-room/`

Files:
- `issues/YYYY-MM-DD.json`: the built issue, dated by local day.
- `feeds.json`: per feed, `etag`, `last_modified`, `last_attempt_at`, `last_success_at`, `next_retry_at` and the last error; plus `last_build_at`. Only `last_success_at` counts as fresh; a failed attempt never does.
- `feeds/<feed>.json`: that feed's last good parsed items, with each item's `first_seen_at`. A re-fetch merges into it by id, keeping `first_seen_at` and the longer summary and existing image when the new copy is sparser.
- `build.lock` and `.lock`: the build and write locks (§4).

Keep 30 days of issues and delete older ones on each build. The "already featured" list is read from kept issue files strictly older than the date being built, not stored separately. Feed caches keep items for the full 21-day candidate window, since an item's final kind is only known after curation.

**Images.** The first release stores image URLs, not image files: cards load them from the publisher, with a monogram fallback (§2). Downloading images would mean fetching arbitrary hosts named by feeds, which needs SSRF-safe fetching, checking each file's leading bytes rather than trusting Content-Type, refusing SVG (it can run script on Proseview's origin), `X-Content-Type-Options: nosniff`, and choosing small size variants, since WordPress originals usually exceed a 400 KB cap. If past issues should keep their images, a later phase caches only the lead image that way, in `images/<sha>.jpg|png|webp`, served through a route that checks the filename pattern (like `/api/reentry/writer/image`) and deleted when no kept issue refers to it.

## 8. Relationship to the re-entry card

The writer card moves to the Reading Room as "Writer of the day". The re-entry card goes back to being purely about the book: scene, brief and ideas. The **"Writers on Overview"** setting is removed.

**Open question:** keep a one-line teaser on the re-entry card, such as "Today in the Reading Room: Octavia E. Butler", or drop it. Recommendation: drop it, so Overview stays about the book.

## 9. Server and UI

- `proseview/reading_room.py`: sources table, fetch, normalize, filter, dedupe, score, curate, store, and the cross-platform lock helper. Writer and quote helpers reuse `writers.py`.
- CLI: `proseview reading-room build [--out DIR] [--agent NAME | --no-agent | --compare] [--cached-feeds]` builds an issue from the live feeds and writes it as JSON plus a plain readable summary, without the server or the tab. `--compare` builds the agent and rule issues from the same candidates and writes them side by side with the curator's rejections. `--cached-feeds` makes no HTTP feed fetches and rebuilds from the saved feed caches (§7), so the curator prompt, scoring and floors can be tuned repeatedly during phase 0 without hitting the feeds again (`--cached-feeds --no-agent` makes zero network calls). Phase 0 uses it.
- **"Why not?" view.** A small link in the masthead opens two short lists: "Cut" (rejected items with their reason codes, and items dropped by the rules in §4 step 7 with the rule) and "Good, but not in today's issue" (`not_selected`, no reason given). Hidden when the rules built the issue.
- Routes:
  - `GET /api/reading-room/issue?date=` returns the stored issue with `{building, built_at, sources_ok, sources_total}`. It never fetches anything itself. If today's issue is missing and a build is allowed, it starts one in the background and returns the most recent earlier issue, or an empty state, with `building: true`. This request, sent when the tab is opened, is the only thing that starts a daily build.
  - `POST /api/reading-room/refresh` (behind `_authorize_mutation`) starts a background build, at most once an hour, and returns at once.
  - `GET /api/reading-room/image?file=` serves cached lead images, only once that later phase lands (§7).
- Template: a new `tab-reading-room` panel and nav entry. JS in a new `assets/js/78-reading-room.js` (avoiding collision with `75-file-management.js`) that loads the issue when the tab is opened, never on page load, and polls every few seconds while `building` is true.
- **Try on a scene** reuses ordinary scene discussions: it calls `openDiscuss` (`assets/js/68-discuss.js`) with `{ kind: 'scene', path }` and the technique quoted in the prompt. The default scene is the hero scene from `reentry.select_hero_scene`, sent with the issue response so the button can show its title. The ▾ list is built from the scenes already in the page (the Overview scene list), ordered by manuscript order with the hero scene first, filterable by typing, and keyboard-navigable; it needs no request. The button is hidden when no agent is configured, in `PROSEVIEW_STATIC`, when privacy-locked, or when the book has no scenes yet (`select_hero_scene` returns no scene), so it never reaches `openDiscuss`'s "Open a scene…" toast.
  - **Keep an unsent draft.** `openDiscuss` sets `input.value = options.prefill || _discussPreservedDraft`, so a plain `prefill` would replace a draft the writer had left for that scene. This button instead appends the technique below an existing draft, separated by a blank line, and only fills an empty box with it. That needs a small option on `openDiscuss` (`prefillMode: 'append'`), leaving every other caller unchanged.
- **Serving an issue.** `GET /api/reading-room/issue` applies the "AI & publishing items" switch as it serves the stored issue: with the switch off, tagged items are removed from the lead and picks and nothing is moved up to replace them, so the issue is just shorter (if the lead is removed, the first remaining non-subscriber pick becomes the lead; if none qualifies, the issue is served with no lead).
- **General discussion of an item** (later; its own piece of work). Discuss is built around a book file today: `openDiscuss` refuses to open without a scene or file, and conversations are keyed by `kind:path` (`discussDocumentKey`) and stored per document on the server. It would need a new `reading-room` document kind keyed by item id, server-side storage for it, a prompt that quotes the item as data, and, before anything else, a way to run each agent client (Codex, Claude, Agy) with file and shell tools turned off (§6). If a client can't, the button doesn't appear for that client.
- Images: `<img loading="lazy" referrerpolicy="no-referrer">` with an `onerror` swap to the source monogram.
- Static snapshots: the tab is hidden in `PROSEVIEW_STATIC`.
- Phone (remote mode): a single-column layout; the lead image is capped in height.

## 10. Code to reuse

Holdview (`~/github/holdview`) has a news page with much of this plumbing already written and tested. Where a piece fits, copy it in and adapt it to Proseview's needs rather than writing it fresh; nothing is imported across projects. Likely candidates, all in `holdview/`:

- **Feed parsing and cleanup:** `news.py` `parse_rss`, `_extract_rss_image`, `_clean_text`, `useful_summary`, `_whole_sentences`, `_parse_iso_dt`, `sanitize_url`, `sanitize_image_url`. They need the fixes in §4 step 2 (Atom links and dates, `content:encoded` images, tracking parameters) and none of the finance-specific checks.
- **Variety and grouping:** `news.py` `_interleave_sources` for the per-source preference; `news_feed.py` `cluster_news_cards` as a starting point for §4 step 4, with the longer window and proper-name matching.
- **Item merge and backoff:** `news.py` `compute_article_id` (reduced to guid or canonical URL), `_merge_two_items`, and the per-provider backoff helpers.
- **Locking:** `news.py` `_news_write_lock` as a pattern, extended with the Windows branch (§4).
- **Safe fetching, for later phases:** `news_net.py` `safe_fetch` and its IP checks, with an overall deadline added. Only needed once images or articles are fetched from hosts outside the fixed source list.
- **Cards:** `static/market-panels.js` `sourceMonogram` and the thumbnail-with-fallback markup.

## 11. Phases

0. **A week of article selections, no UI.** Build only what the central question needs, behind the `proseview reading-room build` command (§9): fetch, normalize, filter, dedupe, the curator call with tools off and its grounding and fallback, the rules, and the enforcement step. No writer, quote, on this day or craft card yet. Run `--compare` daily for a week with the full source list and read the lead, picks and reasons. Two questions: do the issues consistently contain something worth reading, and is the curator's selection clearly better than the rules'? Check its rejections too: good cuts, or good items lost? Also confirm which agent clients can run the curator with tools off. If the answer to either question is no, change sources, windows, prompt and scoring here, before building anything else. Note what the week shows in this proposal.
1. **A first issue in the app.** The sources phase 0 kept, with everything it settled; background build on tab open with locking; the curator as the main path when an agent is configured and its tools can be turned off, the rules otherwise; the companion sections (craft technique, writer of the day with its rule-chosen quote, on this day); tab UI with lead, picks and reasons, monograms and the companion sections. **Try on a scene** on the craft card when an agent is configured. The writer card moves from the re-entry card to the Reading Room in this phase, and the "Writers on Overview" setting is removed (§8), so a writer never shows in both places.
2. **Grouping and topics in the UI.** "Also in" lines from the curator's groups; the "AI & publishing" tag, cap and switch; the "Why not?" view; the agent picking writers beyond the starter list.
3. **More of the page.** The literary agents section with its Settings list; past issues. Optionally, cached lead images (§7).
4. **Later.** Full-article summaries for the lead only (fetch, extract, summarize, and check every sentence of the summary against the article text); general discussion of an item, once agent tools can be turned off (§6, §9); an in-app reader; per-source settings; saved items; and possibly a forums strip (top posts from book and writing subreddits, off by default; Reddit often refuses clients that aren't logged in, and top posts are noisy, so it isn't in the plan yet).

## 12. Tests

- **Feed parsing:** RSS 2.0 and Atom fixtures; Atom with `self` before `alternate` links and both `published` and `updated`; HTML and the WordPress trailer stripped from summaries; summaries cut at a whole sentence; images from `content:encoded` and the widest `media:content`; tracking pixels dropped; bad dates falling back to `first_seen_at`; oversized responses refused.
- **Fetching:** a 304 uses the feed's stored items and updates `last_success_at` even when no item is inside the window; a failed or malformed feed uses its last good items and lowers the masthead count; a slow feed is cut off by the overall deadline; a 429 sets `next_retry_at`; a gzip body is decompressed whether or not it was asked for, and one that expands past 5 MB is refused.
- **When builds run:** nothing is fetched at server start or before the tab is opened; opening the tab on a new local day starts one build; a second open the same day doesn't. The CLI builds an issue without a server.
- **Ids and dedupe:** the same URL with tracking parameters; the same URL from two feeds; the same story from two outlets with different headlines a day apart; ids stable across rebuilds.
- **Windows and enforcement:** a 10-day-old item from a news-default feed reaches the curator; tagged as an essay it is eligible, tagged as news it is dropped after curation with the rule recorded, and a 5-day-old business item stays eligible under the 7-day business window; an item featured in any prior kept issue is never featured again, while a same-day refresh or CLI rebuild keeps today's candidates eligible; roundups, ebook sales and sponsored posts are never lead or picks; a curator-chosen subscriber lead is demoted to a pick and replaced by the highest-ranked non-subscriber pick (or no lead if only subscriber picks remain); a second "AI & publishing" item or a third news item chosen by the curator is dropped; dropped slots aren't refilled with unranked items.
- **Scoring:** deterministic picks are stable for a given date and candidate set; variety is preferred among close scores but a weak item of a missing kind isn't chosen over a strong one; items below the floor are never picked, so a thin candidate set gives fewer than four picks.
- **Literary agents:** a Bluesky RSS fixture renders as the section (preferring original posts over reposts); invalid handles, IPs and `localhost` are refused and never reach a URL; post text is escaped, capped and never in the curation prompt.
- **Craft card:** lane rotation is stable for a given date, with or without an agent; the lens line names the guide's book and author; examples are labeled "Illustration" and never presented as quotes from the book; **Try on a scene** opens a scene discussion on the hero scene with the technique in the prompt, its ▾ list opens a discussion on the chosen scene instead, appends to an unsent draft instead of replacing it, and is hidden with no agent, in static mode, when locked or when the book has no scenes; `↻ Another` steps through `DISCUSS_CRAFT_LENSES` without a request.
- **Choosing the curator:** Auto picks the first agent in order Claude, Codex, Agy that can run with tools off, and the rules when none can; a named agent that is missing or can't turn tools off gives a rules issue with the reason in the masthead, never a different agent; Off makes no agent call; two books with different `discuss.agent` values get the same curator and issue; the issue records the curator and model.
- **Curation:** fixtures of curator output: rejected items never appear in the issue and keep their reason codes; unchosen items are `not_selected` with no code and stay candidates for later issues; curator tags override source kinds and the AI regex; curator groups merge and split rule groups; unknown ids are ignored and too many of them discard the output; unknown kinds or reason codes are ignored; fewer than four picks is accepted; an overlong reason is trimmed; markup in a reason is escaped; malformed JSON or a timeout falls back to the rules for the whole issue, never a mix, and the issue records the mode and why. The prompt contains nothing about the book. A candidate headline containing instructions doesn't change the output's shape. The curator's turn is started with tools off, no project context and the neutral folder as working directory; a client without a tools-off option never runs the curator and the issue records the rules mode.
- **CLI:** `--compare` writes both selections from one candidate set, with rejections, not-selected items and enforcement drops; `--no-agent` makes no agent call; `--cached-feeds` makes no HTTP feed fetches and builds from the saved feed caches (`--cached-feeds --no-agent` makes zero network calls).
- **AI switch:** turning the switch off removes tagged items from an already stored issue on the next `GET` (promoting the first non-subscriber pick if the lead was removed, or leaving no lead if none qualifies), without a rebuild, and turning it back on restores them.
- **Quotes and on this day:** fixtures from real Wikiquote pages: a redirecting title is followed; the quote comes from a top-level item under "Quotes", with its work heading as the source, never from "Quotes about …" or a nested citation line; markup is cleaned; dialogue, fragments and over-long items are skipped; a page without a suitable item yields no quote; the quote is chosen by rule after the writer is known, and no agent output can select or change it. On-this-day events are filtered by description without extra requests.
- **Privacy:** no book text or book metadata in the curation prompt; the curator never runs with the book folder as its working directory or with tools on; no fetching while locked and no images loaded; nothing fetched when the setting is off; two books' servers see the same issue.
- **Concurrency:** on POSIX and Windows, two processes starting a build at once fetch and call the curator only once and produce one complete issue; a process killed mid-build doesn't block the next build; a refresh during a build joins it; the hourly limit holds across a restart.
- **Storage:** issues older than 30 days are pruned; each feed cache keeps only its kind's window. If lead images are cached: the image route refuses path tricks and SVG, and unreferenced images are deleted.
- **Server:** `GET /issue` never makes a network call itself; refresh requires the session token and is rate-limited.
- **E2E:** the tab opens, renders an issue from fixtures in light and dark, shows a short issue cleanly, cycles `craft_guides.json` lanes with `↻ Another`, shows monograms when images fail, polls while building, opens a scene discussion from **Try on a scene**, and lays out at 375 px.
