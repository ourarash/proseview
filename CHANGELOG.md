# Changelog

Notable changes in each Proseview release. When a version is tagged, its
section here becomes the release notes on GitHub.

## 0.7.0 — 2026-12-27

### Added

- **Plans.** Track the work you mean to do on the book as plans: Markdown
  files in the book's `plans/` folder, each with a number, a priority, linked
  scenes and chapters, and comments. Agent replies and whole conversations
  can be kept with a plan, and a plan can be pinned beside the chat.
- **Links.** A new view of what one scene sets up and another pays off, and
  of lines and images that echo. An agent reads the scenes and checks each
  match against both of them. Links show in two columns with a reason and a
  confidence, open both scenes side by side, and can be filtered by scene,
  kind and confidence. Chats can read the links and propose changes.
- **Arcs.** Follow two characters, or one, across the scenes they share as a
  line chart of closeness, fear or desire, with the turns marked and what
  leads up to them. What-if cards from a chat can be added to a plan, and an
  arc can be copied to a new plan.
- **Outline.** The scene list is its own view, with Board and Grid beside
  Table and Cards. Plan new scenes from the cards and insert them between
  existing files without renaming anything.
- **Activity bar.** Above 700px every view, Files and Settings sit in a
  narrow bar on the left. Phones and zoomed pages keep the tab strip.
- **Ideas in Plans.** Every plan now has a type: **Idea**, **Revision** or
  **Research**. Plans from before read as revisions. Ideas have a
  priority like every plan (P1 unless you pick another). Jot one in the box at the top of Plans and press Enter. Ideas get
  an amber mark and an Ideas filter, and **Make it a revision** or **Drop**
  sorts them later.
- **Footnotes.** Write `[^1]` in a scene and `[^1]: the note` below it, the
  syntax GitHub, Obsidian and Pandoc use. The editor shows a small number
  that jumps to its note, **⌘⌥F** or the **Footnote** button adds one, and
  the Book view lists each scene's notes after it. PDFs set notes at the foot
  of the page, Word gets real footnotes, and EPUBs get pop-up notes, numbered
  through the whole book.
- **Quick plan pop-up.** **⌘⇧P** (Ctrl+Shift+P), **New plan for this scene**,
  **Add Plan…** on selected prose, and **+ New plan** in the phone's menus
  open one small pop-up. Start a new plan or idea there, or add your text as a
  comment on an existing plan using the Plans search. The open scene is
  linked, and **More details** opens the full New plan page.
- **AI features switch.** **Settings → General → AI features** turns every
  AI feature off on this computer: the agent tabs, suggestions, Beat map,
  Links, Arcs, Catch me up and the rest disappear, and Proseview refuses to
  start any agent. Your files, chats, beat maps and links stay on disk, and
  switching back on brings them back.
- **Inspiration.** A new view with one small literary issue a day: a lead
  story and picks from literary magazines and book news, a craft technique of
  the day with flat and working examples and passages from famous books, a
  writer and quote of the day, and On this day in literature. Articles open in
  a reader, can be saved, and can be discussed with an agent that never sees
  the manuscript. A connected agent curates the issue and explains its picks;
  without one, simple rules pick it. Follow literary agents on Bluesky and
  public writing forums (off by default) under **Settings → Inspiration**.
  `proseview reading-room build` builds an issue from the command line.
- **Pick up where you left off.** After a break, Overview opens on the last
  scene you worked on, with its closing lines, your latest TODO or NOTE, and
  its goal and conflict. **Continue writing** opens it at those lines, and
  **Catch me up** asks your agent for a brief and ideas for the next beat.
- **Writing rhythm.** Daily words, streaks, a chapter heatmap, and words added
  and cut, from Proseview's daily record and your Git history.
- **Find and replace across the book** (`Cmd/Ctrl+Shift+H`), with each match
  listed to keep or skip, backups, and one-click undo.
- **Read aloud** from any paragraph, with the browser's voices, macOS voices
  or installed Kokoro voices, and pause and resume.
- **Typewriter scrolling** keeps the line you are writing in place.
- **Bookmarks** in each scene, with margin pins, a list to jump between them
  and keyboard shortcuts.
- **Edit a paragraph's Markdown** directly, and rewrap paragraphs or whole
  scenes with a preview and Undo.
- **Copy a file's path** from the scene and file toolbars.
- **Restart Proseview** from Settings.
- **Chat follow-ups.** Claude and Codex suggest a next message, which Tab
  accepts.
- **Scene story fields** can be edited from Overview's Cards view.
- **Word variety** can be inspected scene by scene.
- **Native app window.** The installed desktop app has back and reload
  buttons in its title bar, a title bar that follows the theme, tab titles
  that name the open view, and opens links in new tabs (Cmd/Ctrl-click or
  middle-click) in one window where Chrome supports tabbed apps.

### Changed

- **The online demo is the real app.** The Alice demo now runs Proseview
  itself in the browser, as the Start a new book page does, so every view
  works there: Plans, Links, Arcs, beat maps, the Outline's Board and Grid,
  find and replace, Mention in chat and New plan for this scene. Changes stay
  in the visitor's page. The chat panel opens with a sample conversation,
  marked as one, and anything that needs an agent says it runs in the
  installed app. A browser that cannot run it gets the read-only copy.

- **Phone layout.** The phone opens on the same Overview as the laptop, drawn
  that way from the first moment. Every view is in the tabs beside the header
  icons, which scroll sideways: Outline, Analysis, Timeline, Links, Arcs, Tasks, Plans and
  Inspiration. Files opens a full-width file list that closes when you pick a
  file, press Files again or press Escape. An open file browser no longer
  pushes scenes off the right edge, which made the phone zoom the page out.
  Outline and Timeline fit the screen, and leaving a scene while editing keeps the text as a draft. The phone pop-up on the Mac shows the QR
  code and address with a Copy button.
- **Cover on a phone** is out of the way: it is the last item in each view's
  menu and at the bottom of Files, no longer beside the tabs or Ask.
- **Settings on a phone** can restart Proseview, and say that the privacy
  password is changed on the Mac.
- **Faster phone refresh.** The phone keeps Proseview's own code between
  refreshes and downloads it again only after an update. Plans, notes and
  other files load when you open them, and what is sent is compressed.
  Refreshing a plan, scene or other view shows a
  placeholder until it opens, not Overview first.
- **Overview and Analysis cards** keep at least 280 to 320px each, even with
  a divider position saved on a wider screen. The Overview cards stack when an
  open side panel leaves them little room.
- **Codex updates without restarting Proseview.** When Codex or its tool helper
  changes on disk, Proseview waits for active work and approvals to finish,
  restarts its Codex connection, and resumes the same conversations with their
  history and model choices intact.
- **Step through a check's marks.** A mark's card now has ‹ 2 of 17 › (or ←
  and →) to go to the check's next or previous mark in reading order. Echoes
  step one echo at a time. The card stays where it is, a ring shows which mark
  it is about, and the text scrolls only when the next mark is off screen. You
  can drag the card by its header to a spot you like; double-click the header
  to put it back under the mark. For Repeats and Echoes, "Only “word”"
  keeps the arrows to that one word. With the Analysis pane open, the card
  sits in a slot at the top of the pane that never changes height. Its first
  tab, "This scene", holds the scene's word counts and variety, the words it
  leans on most, and the checks that stand out; click one to turn it on.
  Each check you turn on adds a tab with its card, starting on a mark
  already on screen. With the pane closed, the card floats by its mark. The
  card is quieter too: the explanation folds behind "About …", and asking an
  agent is one "Suggest ▾" menu next to "Discuss in chat".
- **Easier tooltips.** Long tooltips and ⓘ notes across Proseview are now a
  short opening line and a few bullets. A button's tooltip waits a moment
  before showing, stays away while you click, and opens on a side where it
  covers no other control.
- **Scene frontmatter** shows as readable properties.
- **Saving keeps Windows line endings**, so a file checked out on Windows is
  no longer rewritten line by line, and renaming a file only by its case
  works on Windows.
- **Choosing the book folder in the app** takes effect in chats at once.
  Before, a chat about a scene failed until Proseview was restarted.
- **`proseview` no longer opens your browser.** It prints the link to open
  instead. Pass `--open` to have it open the browser as before.

## 0.6.0 — 2026-11-27

### Added

- **Proseview on your phone.** `proseview --remote` publishes Proseview to
  your phone over Tailscale (`tailscale serve`), letting in only your own
  Tailscale login. On the phone: a focused home screen with Continue reading,
  TODOs, and chapters, continuous reading, full-width scenes and notes, a
  plain-text Quick edit that works with voice dictation, tap a paragraph to
  add a TODO or note, and chat with Codex, Claude, and Antigravity. Drafts
  stay on your phone until saved, edits made on your computer are never
  silently overwritten, and a banner says when your computer is asleep.
  Settings shows a scannable QR code, and your computer stays awake while
  remote mode runs.
- **Scene labels.** Give a scene a label in its frontmatter (`label: Main
  Plot`), or pick one from the dropdown while reading. Labels show as a color
  in the sidebar, Overview, Read the book, and the timeline, and can be added,
  recolored, renamed, or removed under **Settings → Appearance → Labels**;
  renaming or removing one updates every scene that uses it.
  `story.label_field` points labels at a field you already use, such as `pov`.
  YAML files in the book can now be edited in the dashboard too, with syntax
  validation before saving.
- **Scene illustrations.** The picture button in the scene toolbar asks Codex,
  Antigravity, or Claude (with an image tool connected) for an illustration of
  the scene in one of six styles. Previews wait above the scene until you
  insert one; it then saves in the chapter's `assets` folder, linked from the
  scene with a relative path (so Obsidian, VS Code, and GitHub show it too),
  and its source, alt text, and width can be edited in place. Ask for changes
  in the chat that made it.
- **Cover when idle.** The privacy screen can cover the page automatically
  after a set idle timeout configured in Settings (off by default).
- **Prompt context & token usage.** Click the open file's name under the chat
  box to send the scene's beat map, full text, story notes, or neighboring
  excerpts with your questions in that conversation (all off by default). Each
  message shows roughly how much it sent, and each reply shows token usage and
  context fullness.
- **Queued messages can be edited, removed, or sent now** from the message
  itself, which shows its place in the queue.
- **Rewrite options can be picked.** When a reply offers several rewrites,
  each can be selected and sent back as a request, keeping its scene and line.

### Changed

- **One-line installer includes Claude support.** `install.sh` and
  `install.ps1` now install `proseview[claude]` by default so the Claude tab
  works out of the box when Claude Code is installed.
- **Clearer onboarding & agent guidance.** When an AI agent is not detected or
  Proseview runs in the browser demo, the sidebar explains what Codex
  (OpenAI), Claude (Anthropic), and Antigravity (Google Gemini) are, what they
  can do, and how to connect them.
- **Send to Group** moved into the menu beside **Send**.
- A selection attached to a message is cleared once the message is sent.
- **Word variety** flags far fewer scenes: the nearby-words range is now
  0.66–0.72 (was 0.74–0.77, which flagged 38 of Alice in Wonderland's 39
  scenes; now 4). A book still carrying the old range from `proseview init`
  gets the new one.
- **Read the book** live-reloads changes to scene files as they happen, as the
  scene view does, without moving the text you are reading.
- The Overview scene table is more compact.
- The old pandoc export (`--engine pandoc`) is removed; the built-in writer
  makes every format.

### Fixed

- Previous-scene tail previews render callouts, inline formatting, and
  paragraph spacing cleanly without leaking HTML comments or reference links.
- Saving a scene label no longer races with a concurrent scene refresh.
- Saving a note no longer adds a blank line after its frontmatter.
- A TODO or note added to a paragraph that starts with italics, bold, or a
  link no longer fails to find the paragraph.
- Antigravity turns are no longer cut short by opening chat history or
  exporting while the agent works.
- Claude uses your installed Claude Code even when Proseview is started from
  the Dock, where `~/.local/bin` is not on PATH.
- The selection menu stays where you drag it instead of jumping back.
- Opening Read the book and moving straight on no longer jumps back to the
  start.
- Folders left open in the file browser stay open after deleting or renaming a
  file there.
- Beat Map moment cards and active-sentence highlights now maintain clear
  contrast on light themes.
- Switching between agent tabs in the hosted static demo updates the panel
  immediately instead of lagging behind an async check.
- Fresh books started with `proseview new` open directly onto their starter
  scene with clearer first-run guidance.

## 0.5.1 — 2026-11-19

### Added

- **A one-line installer.** On macOS or Linux,
  `curl -LsSf https://ourarash.github.io/proseview/install.sh | sh`; on
  Windows, `irm https://raw.githubusercontent.com/ourarash/proseview/main/site/install.ps1 | iex`.
  Nothing needs to be installed first: it gets uv, which brings its own
  Python, installs Proseview, asks where your book is (or starts one in
  Documents/Proseview/MyNovel), adds a Proseview icon to the Desktop and
  opens the book. Running it again updates Proseview.
- **Proseview remembers your book.** Plain `proseview` (and the Desktop icon)
  opens the last book you used; a book in the current folder still opens
  first. `proseview open` chooses a book in the system's folder picker,
  `proseview new` starts one with its first scene, and
  `proseview ~/path/to/book` opens a folder without `--root`. With no book
  to open, Proseview asks for one instead of opening your home folder.
- **Reviews ask before reading an existing chat.** Running a review in a chat
  that already has messages asks whether to start a new conversation, since
  earlier reviews and requests would shape what it finds. **Run in this
  chat** keeps the old behaviour, and a remembered choice can be changed
  under Customize.

## 0.5.0 — 2026-11-19

### Added

- **Scene reviews.** Opening an agent's tab on a scene offers four reviews:
  **Quick critique**, **Deepen & layer**, **Craft review** through a writing
  book (McKee's *Story*, Coyne's *The Story Grid*, Cron's *Story Genius*,
  Snyder's *Save the Cat!*, King's *On Writing* or Lamott's *Bird by Bird*),
  and **Comedy review**. Run one with its defaults, or Customize it: review
  this scene, its neighbours, the chapter or any selection; choose the lanes
  to look at, how many findings to get (remembered for each review and
  book), whether to list what already works, and whether to check the draft
  against planned beats. Each finding quotes the passage (**Before**), says
  what goes wrong for the reader (**Why**) and gives a replacement to paste
  (**After**). An optional open critique lets the agent choose its own form.
- **Compare and apply.** **Compare** beside a quoted suggestion opens the
  passage as it stands next to the suggested text, with the changed words
  marked. Tick the findings you want, add a note to any of them, and
  **Prepare request** writes "Apply items 1, 3." with your notes; a finding
  shows **Applied** once the saved text matches.
- **The Group.** One conversation with two or three agents, each on Codex,
  Claude or Antigravity, in the roles of a Story Editor, a Voice Editor and a
  Continuity Editor. They read the same scene and answer one another; ask
  them all or `@mention` one. Presets run set workflows, and recaps list the
  agreed edits as Before and After, the choices left to you, and what was
  withdrawn. Profiles and conversations are kept between sessions.
- **Send to Group.** Fork any finished chat into the Group, with the whole
  conversation, or only the last few exchanges and an optional summary of
  the rest. **Second opinion & recap** has the others weigh in, the first
  agent answer them, and a recap close it.
- **Antigravity.** Agy, the Antigravity CLI, joins Codex and Claude as a
  third agent, in its own tab and in the Group, Beat Map, highlight
  suggestions and side questions, under your own sign-in.
- **Beat Map.** Your agent maps a scene's beats on an estimated tension line
  and lists its moments by kind (dialogue, action, inner thought, silent
  reaction); click a moment to jump to its paragraph. It is made only when
  you ask, saved with the book, and marked out of date when the scene
  changes.
- **Side questions, Send now and message recall.** `/btw` asks a side
  question in its own tab without disturbing the main chat; **Send now**
  steers or interrupts a turn already running; the arrow keys bring back
  messages you sent.
- **Install the dashboard as an app** in Chrome or Edge. It opens in its own
  window, and says so plainly when Proseview is not running.
- **A5 and font sizes in export.** PDF and Word exports offer A5, and PDF font
  sizes can be set from the CLI, saved layouts and the print preview.
- **Chapter and book word counts** beside the scene's, while reading and
  editing.

- **Privacy screen.** Hold Cmd (Ctrl off a Mac) and tap J twice to cover
  the page at once with a plain budget spreadsheet in the page's theme; the
  tab reads "Budget" with a grid icon. The same again uncovers it, with any
  unsaved edit, the caret, the scroll and a running agent reply exactly as
  they were. A covered page stays covered through a reload, a new tab
  and a restart until you uncover it. An optional password, set in Settings
  or with `proseview privacy-password`, is kept only as a salted hash in your
  user folder; with one set, uncovering asks for it.

- **Callouts.** A quotation that starts with `[!type]`, GitHub's and
  Obsidian's syntax (`> [!letter] A letter, undated`), is now a framed box of
  book text: a letter, a text message, a sidebar. It shows as a box in the
  reader and the editor, prints as one in EPUB, PDF and Word, and counts as
  prose. It looks nothing like a TODO or note, which stay comments that never
  print, and a callout with no title prints no word for its type. Each type
  can have its own background per screen theme and for print, under
  `callouts:` in `.proseview.yaml` or a book style's `style.yaml`, and
  GitHub's five types (note, tip, important, warning, caution) come with
  quiet colours in every theme. The
  editor's **Callout** button makes one, its type can be changed on the box,
  and a save rewrites only the lines you changed, in callouts and quotations
  alike. Exports used to print a callout as a quotation with its title in
  bold.

- **A home page, and a book you can start in the browser.** The site now
  opens on a page about Proseview, with the Alice demo moved to `/demo/`.
  "Start a new book" (`/write/`) runs Proseview itself in the browser, with no
  install and no server: chapters, scenes, the editor, Read the book and EPUB
  export, with the book kept in that browser and downloadable as a zip of its
  folder. PDF, the agent panel and your own folders still need the installed
  app.
- **Word export.** Export makes a Word document (`.docx`) beside the EPUB
  and PDFs, for an editor who marks up the text with tracked changes, in
  Word, Google Docs or Pages. In the Manuscript style it is standard
  submission format: Times New Roman 12 pt, double-spaced, a title page with
  your contact details and the word count, each chapter a third of the way
  down a new page, and "Surname / TITLE / page" at the top with a real page
  number. Classic, Modern and Romance make a reading copy with the title
  page, front and back matter and the style's chapter openers. Everything
  is set with named styles (Normal, Heading 1, Scene Break, ...), so an
  editor can restyle the book and chapters show in Word's navigation pane.
  The file is checked after export, the dialog previews it a chapter at a
  time, `proseview export --format docx` makes it from the command line, and
  it works in the browser version too. *All formats* now makes all four.
- **Polish a selection with `P`.** Select text in reading mode and press
  `P`, or choose *Polish selection* from the selection menu, to send it to
  the agent with your saved "Polish…" instruction (or "Polish this").

- **Print layout in Read the book.** A *Text | Print layout* switch shows
  the book as Export lays it out: the real PDF in your export style and trim,
  opened at the chapter being read, with words you can select and copy, one or
  two pages at a time, zoom, pages in your theme's colors, the style, kind of
  PDF and trim or paper picked from `Aa` (and kept as Export's), and Focus (`F`) to
  hide the bars (`Shift+F` for full screen). *Print layout* in a scene's More menu opens it at that
  scene. The Export dialog's PDF preview is now the whole PDF in the same
  viewer, instead of pictures of the first three chapters.

- **Echoes and Sticky Sentences.** Two new highlight passes in a scene's
  Analysis tab. *Echoes* marks words that come back within 50 words of each
  other, counting their forms (walk, walked, walking) and skipping names and
  everyday words. Every word of an echo is marked, with a small 2/3 saying
  which word of the echo it is and how many it has; the first is
  lighter, and pointing at one lights its partners in their own colour (as
  pointing at a Repeats word lights its other uses, in all its forms; Repeats
  words are numbered the same way, 2/6 for the second of six uses, with the
  paragraph's count on the word's card). The row's
  count is of echoes, not words. *Sticky Sentences* marks
  sentences of 10 or more words where more than 60% are glue words (the, of,
  in, her), with the share on the mark; sentences wholly inside dialogue are
  skipped.

- **Dialogue Tags.** A highlight pass that marks the "she said" beside
  dialogue when its verb is not said or asked ("she cried"), when it carries
  an adverb ("said sternly") or a phrase doing an adverb's job ("said in a
  sad little voice", "with a sigh", "under her breath"), or when it is not a
  speech verb at all ("Fine," she smiled), and marks the start of six or more
  dialogue paragraphs in a row with no tag (a line with an action beat
  counts as attributed). While it is on, its row lists how many of each kind
  the scene has, and what share of its tags carry an adverb, against the
  12% ProWritingAid suggests.

- **Dialogue.** A highlight pass that tints everything inside quotation
  marks, which is exactly what the Dialogue % counts.

- **One list of checks.** A scene's Analysis tab has a single list of
  checks, grouped Words, Dialogue, Style and Rhythm, in a fixed order. Each check's
  row shows its examples, how many marks the scene has and, where it has
  one, its rate ("41.2% of words", "2.1 per 1,000 words"), worked out from
  its own marks; an unusual rate is amber, with "vs typical" for your book
  beside it. Words and word variety, which mark nothing, are one line at the
  top, with their typical ranges on hover and an ⓘ that says in plain words
  what Variety (MATTR) and MTLD measure and how, the ranges in use and where
  they come from.
  The old Measures tiles, which repeated these numbers, are gone. First
  Person says when a scene is told in first person, so nothing is marked.
  Lyrical and Hyperbole are folded under *More checks, off by default*.
  *Clear* sits on the first group's line, shown while a check is on.

- **Sentence length.** A scene's Analysis tab opens with a strip of its
  sentences, one bar each in reading order, against the scene's average,
  with paragraph starts and dialogue shown. *By length* switches to how many
  sentences fall in each length band, against your typical scene. Hovering
  shows the sentence or the count, and pointing at a bar lights its sentence
  in the text without scrolling; clicking a bar brings its sentence into
  view and lights it, and clicking a band tints its sentences. The averages
  behind it are under the ⓘ beside it. ⤢ opens it in a larger window that
  leaves the page usable and can be moved and resized; it remembers where
  it was left, and a double-click on its title puts it back.

- **Suggestions on a highlight.** Click a highlighted word while reading
  and a small card opens under its line, saying what the check found.
  *Suggest with Codex* and *Suggest with Claude* each ask once, and can run
  at the same time, for three rewrites of the sentence the mark is in (the
  whole paragraph for a run of untagged dialogue), each with a one-line
  reason and, for a sticky sentence, its glue-word share. Each agent's answer
  is kept, says how long it took, and can be asked again. The request stays
  out of the chat and its History, and leaves no session in Claude Code's own
  list. *Use* puts a rewrite in the scene and saves it, as one change you can
  undo. *Discuss in chat* opens the agent tab with the passage selected and a
  starter you can edit before sending. The page never scrolls for any of it.

- **Taking a suggestion back.** Text a suggestion put in keeps a faint
  dotted underline for the session; clicking it shows what it replaced, with
  *Restore original* and the other rewrites to switch to. In reading mode,
  Cmd/Ctrl+Z takes back the last suggestion used in the scene. History names
  each such save ("Suggestion: Sticky Sentences (Codex)").

- **Suggestion settings.** Settings › Suggestions (or the gear on the card)
  sets, for Codex and Claude separately, the model and effort ("Same as
  chat" unless you pick), the tools (none, read the book, or read the book
  and the web; never edits), and which of their MCP servers start (none,
  unless switched on). For the book: whether the agents read its own
  instructions as the chat does (Claude its CLAUDE.md and what that points
  to, Codex its AGENTS.md), whether they see the passage's paragraph or the
  whole scene. The prompts are
  editable too, one shared and one per check, each with Reset to default;
  only what you change is written to `.proseview.yaml`. *Try it* runs a sample
  suggestion and shows the model, the files read, the tools used, the MCP
  servers and how long each step took. Hovering "Suggested by" on the card
  names the model and effort.

- **Word variety in Settings.** One *Word variety* setting replaces Genre,
  which only ever set the typical MTLD range. It sets what counts as typical
  for Variety and MTLD in the Analysis tab: a preset (Children's,
  Contemporary, Literary, Fantasy / sci-fi), each showing its numbers, or
  *Custom…* with your own. A preset is saved as `genre:` as before, Custom as
  `mattr_band` and `mtld_band`; existing files keep working. The Analysis
  tab names the ranges by the same name ("Typical: 85–110 (Literary)"), and
  the setting has the same ⓘ as the scene's line, saying what Variety and
  MTLD are.

### Changed

- **The Writers' Room is now the Group**, and its tab sits after the agent
  tabs, with Beats before them.
- **Plain messages when no agent can run.** The sample book shows the agent
  tabs and the Group, each saying that no agent was detected and how to
  install Proseview, instead of an error. Beat Map's buttons are disabled
  with a reason when no agent is detected, and an agent that is missing is
  greyed out in its picker.
- **No automatic related-file suggestions.** Mention files with `@` instead.
- **A newer installed Claude CLI is preferred** over the copy bundled with the
  SDK.

- **Highlight marks load with their scene.** The dashboard no longer
  carries every scene's marks; each scene's are fetched when it opens (from
  files beside a published snapshot), which roughly halves the page.

- **Analysis highlights that mark what matters.** Crutch words, hyperbole and
  first-person pronouns are no longer marked inside dialogue, where they are
  how a character talks. First Person marks nothing in a scene told in first
  person, by its `pov:` or by its narration. Comedy Beats, which marked every
  exclamation mark and dash, is replaced by **Sentence Openings**: three or
  more sentences in a row that begin with the same word. Each check has one
  explanation of what it marks, why it can matter and what to try: behind
  an ⓘ beside its row, and on the card a mark opens when clicked.

- **No hover card on highlight marks.** Pointing at a marked word no longer
  pops up a description; clicking it opens its card, which says the same and
  what it found.
- **A new look for the dashboard.** One header holds the name, the tabs,
  search, Read the book and Export. The Overview opens on a **Progress** card
  (the book against its goal, then today, pace, streak and days to finish)
  and **Pick up where you left off**, the last five scenes by title. The scene
  list shows a title and a word count, with a tag only when a scene is not a
  draft. Analysis opens with **What stands out** in plain sentences, with the
  full table folded under it, and its labels say "word variety" rather than
  MATTR and MTLD (the ⓘ still names them). Settings is a plain form, with the
  colour theme moved there and the rest under Advanced. Labels are in
  sentence case, figures in the text colour, and new visitors start in
  Graphite Light; a theme you picked is kept. Settings opens as a dialog,
  and a new logo (an open book with a bird leaving it) is drawn to stay
  clear at small sizes, in the header, the browser tab and the website.
- **A calmer, more truthful dashboard.** The Overview drops the repeated
  word and scene cards and the red insights box; TODOs and Notes share one
  **Tasks** tab, and Settings sits behind a gear. Each number has a small ⓘ
  saying what it measures. Goals read the files on disk: "Today" is net
  words (cuts included), the streak counts days a scene was saved, and
  per-chapter figures match the scene table. Click the Today number for
  **What changed**: words written and cut in each scene, from Proseview's own
  daily record (today, yesterday, the last 7 or 30 days) or against a commit
  you pick, each saying what it is measured against. Character Presence and
  Co-occurrence count scenes from `characters:` and `pov:` instead of name
  mentions, which hid a first-person narrator. The **Review** badge marks
  only scenes under the lexical floor, not above it. Tables show scene
  titles, and Keywords skip contractions and everyday words.

- Read the book's `← Overview` is now `← Back` (or `Esc`): it returns to the
  scene the book was opened from, where it was scrolled to, or the dashboard.
- *Preview as PDF…* in a scene's More menu is now *Print layout*.
- `X` in the scene view opens Export for that scene. `P` no longer previews
  the scene as a PDF.

### Fixed

- **Group history lists the newest conversation first on Windows.** Two
  saves within one tick of the Windows clock could list in the wrong order.
- **Built-in skills are recognized with Windows line endings.** A copy
  Proseview had installed, saved with CRLF by a Windows checkout or editor,
  was kept as your own skill instead of following the packaged prompt.
- **Send to Group waits for a restored chat.** Opening a source chat from
  the Group left Send to Group enabled on the previous chat until the restore
  finished, and forking it then opened a dialog that could not be confirmed.

- A check that found nothing in a scene was grayed out, which looked
  disabled though it still turns on. Its name now looks like every other
  check's; only its 0 (and "none" where a rate would be) is muted. The same
  goes for a dialogue-tag kind with nothing to count.

- A scene's Analysis line judged Variety and MTLD against built-in ranges
  (0.65–0.85 and 50–180) instead of the book's `mattr_band` and `mtld_band`.
  Changing the genre in Settings also kept the old genre's MTLD range.

- Sentences no longer end after "Mr.", "Dr.", "e.g." or an initial, nor
  between a closing quote and its speech tag (`"Wait!" she said.`), and
  dialogue in single curly quotes (‘Wait!’) now counts as dialogue, while
  apostrophes (don’t, ’em) still do not. Average sentence length and
  dialogue % may shift slightly for some scenes, because they are now
  measured correctly; Sentence Openings agrees with them on where a sentence
  ends.
- A highlight on a paragraph wrapped over several lines in the file (a
  sticky sentence, a passive, a line of dialogue) was never drawn.
- The Measures tiles never compared with the book: their "Book median" and
  amber marks did not appear.
- The Export dialog's preview was blank in the browser version (`/write/`).
- A repeated word in or after a callout, or in an image's alt text, could
  show its count twice ("3 / 103 / 10") or land on the wrong paragraph.

## 0.4.2 — 2026-10-15

### Added

- **Read the book.** "Read the book" on the dashboard shows the whole
  manuscript as one continuous text, the way an e-reader would: every scene
  in book order under its chapter's heading, with the file browser out of
  the way. Its Aa menu is the scene view's: text size, line width, font and
  theme. A note says what the mode is the
  first few times. A quiet bar at the bottom shows how far through you are,
  skips by scene or chapter (arrow keys too), and opens a chapter list.
  Edit beside a scene (or E) opens it in the editor, and leaving it brings
  you back to the book at that scene. "Read the book from here" in a scene's
  menu opens the book there, and the address keeps your place.

### Changed

- **Codex can search the web**, as in the VS Code extension. Its search is
  Codex's own tool, run on OpenAI's side, so it needs no local network
  access and, as in the extension, does not ask per search. A conversation
  from before also picks up today's standing instructions when it resumes.

- **Claude runs as it does in the Claude Code VS Code extension.** It loads
  your user, project and local Claude settings (permission rules,
  `CLAUDE.md`, skills, MCP servers), uses Claude Code's own system prompt
  with Proseview's instructions added, has all its own tools (a shell, web
  search, web pages, helper agents), and asks in the panel exactly where the
  extension would ask. Proseview keeps two rules of its own: a reading pass
  makes no edits, and every edit goes into the review after the turn.

- **An answer is formatted while it streams.** Headings, lists, bold and
  code show as they arrive, instead of raw Markdown until the answer ends.

- **Claude can edit after a reading pass.** A Claude conversation whose first
  turn was a critique or another reading pass kept that pass's read-only
  tools, so later requests to change a file came back "no file-editing
  tool". The editing tools are now always there and each turn decides: a
  reading pass refuses edits, a question may make them, and every edit still
  goes through the review.

- **Claude's steps name what they touched**, as Codex's do: "Reading
  ch01/01-opening.md", "Searching for “Hatter” in manuscript", "Looking for
  *.md". They used to say only "Reading a file".
- **An agent's edit shows in a scene open in the editor**, as long as nothing
  there is unsaved. The editor used to ignore outside changes until it was
  closed. With unsaved work it still waits, and the save's conflict check
  covers the change.

- **Undo reaches back past a save.** Saving or leaving edit mode used to
  wipe the scene's undo history. Each scene now keeps it for as long as the
  page is open, across saves and moving between scenes, so Cmd+Z in edit
  mode walks back through earlier edits. A change made outside the editor,
  such as an edit by Codex, joins the history as one more step, so it can be
  undone the same way. Undoing is an unsaved change like any other.

- **A lost agent conversation no longer pretends to remember.** When Codex
  or Claude cannot reopen a conversation, Proseview tries to resume it
  whatever the error, and if it is really gone, hands the new one the
  messages you can see, so the context on screen is context the agent has.
  The note says so, and the old conversation stays in History instead of
  being deleted.

- **Codex and Claude may read any file in the project**, as in the VS Code
  extensions. Proseview's standing instructions used to tell the agent to ask
  before looking beyond the open scene. New conversations get the new rule.

- **The steps say what the agent did.** Codex runs everything as
  `bash -lc "…"`, so every step read "Running bash". Now the command inside
  is read: "Reading ch03/07-day-94-silence.md", "Searching for “laptop” in
  manuscript", "Listing plans", "Checking the history". Click a step to see
  the exact command, coloured like a shell line (as approval requests are too). What the agent says between commands appears among the
  steps in its own voice, and the line under "Codex is working" wraps to two
  lines instead of being cut off.

- **The change card is compact.** After a turn that edited a file, the
  panel shows the file and "N changes · saved" with Expand view, Undo all
  and Looks good. The diff opens in Expand view, side by side; the other
  diff views open side by side too. The card goes away when you send the
  next question.

- **Press A to ask about the selected text.** The chip for a selection in
  the panel lights its passage while the pointer is on it, underlined in
  the accent colour, and a click goes to it.

- **An outside edit lights the block it changed** in an open scene, found by
  comparing blocks rather than counting paragraphs.

- **A change Codex or Claude made reads as made.** The review card says
  "Codex changed this file · 7 changes · saved" instead of "Keeping all 7".
  The ticks stay: untick what you want undone. The button is "Looks good"
  when everything stays, "Undo 2 changes" when some does not, and there is
  a quiet "Undo all".

- **Codex and Claude are told where you are, the way the editor extensions
  do it.** Every question says which file is open (and your selection, if
  it is in the panel), and the agent reads the file from the project when
  it needs to. There is no "Attach current" any more, and no Proseview
  instruction telling the agent to discuss only what was attached; that
  line kept it from looking at the repository at all. A quiet line at the
  top of the panel says which file it knows you are in. `@` mentions stay
  in the question as `@path`, as in the Codex and Claude extensions, and
  send the path rather than the file. They show as tinted chips in the
  question box, and the file browser's ⋯ menu has "Mention in chat". `$` does the same for
  skills: pick one of the project's skills and `$novel-reviewer` stays in
  the question as a chip, and the turn runs with it. The text of the open file goes along
  only when it has unsaved edits, which are not on disk to be read.
  Structured passes (critique, continuity, canon changes) are unchanged.

- **Proseview fits a phone.** The online demo and the dashboard read on a
  phone screen: a compact banner, one row of buttons, a two-column scene
  table, card headers that stack, the character chart's legend under the
  plot, and the demo note at the top of the page instead of over the text.
  On a phone a scene's frontmatter starts folded.

- **Recently Modified** lists what changed on disk in the last seven days,
  newest first, with when, and marks files with changes not yet committed.
  It used to read only commits, so a week of uncommitted writing showed "No
  files changed", and a folder without git showed nothing.
- The dashboard no longer has a Font picker: it changed nothing there. The
  reading font is chosen in the scene and file views, where the font and
  theme menus now show each choice on the page while you hover it (or move
  to it with the arrow keys) and go back if you choose nothing.
- A Markdown file with a table opens in the rich editor. The table shows as a
  table and is saved exactly as written; change it in your text editor. A
  table inside a list or quote still opens the file as plain Markdown.
- The agent composer is quieter: New conversation and History are icons
  beside the agent's name, presets are small chips, and the attach button
  and model sit beside Send.
- `Mod-S` saves and returns to reading, in scenes as in other files, as the Save
  button does. `E` reopens the editor where the caret was.
- **No guessing where the book is.** Without a manuscript folder, Proseview
  opens the folder as plain Markdown: reading, editing, search and the agents
  work on every file, and a message on the dashboard asks where the book is.
  *Choose manuscript folder…* saves `manuscript_path` (a folder, or `./` for
  the whole folder) and turns on the scene counts, Analysis, Timeline, Goals
  and Export. It used to treat any folder without `manuscript/` as the book,
  so a vault's character sheets became chapters.
- A scene is a Markdown file in the manuscript folder or in a chapter folder.
  Anything deeper, such as a file in a chapter's `review/` folder, opens as a file and
  no longer counts toward scenes or words, as the file browser already
  showed it.
- Export reads Obsidian's Markdown: a `[[wikilink]]` prints as its text (or
  alias), `![[picture.png]]` embeds the picture found in the vault, a
  `> [!note] Title` callout is a quotation under its title, and
  `==highlights==` keep their words.
- A Codex or Claude tab whose agent is not installed says so and shows the
  commands to install it, instead of offering passes that can only fail.

### Fixed

- After Proseview or Codex restarted, the next question in a conversation
  started a new one ("The previous agent conversation was unavailable"),
  and Codex lost what had been said. The saved conversation is now resumed;
  only one that no longer exists is replaced.
- The reading font changed nothing under the Graphite themes (the default):
  the theme set its own font over the one chosen.
- Pressing `E` (or leaving edit mode) no longer moves the page: the
  paragraph you were reading stays where it was, even though the
  frontmatter box and the editor's spacing change above it.
- The file browser shows where you are: opening a scene from its address,
  or with Next and Previous, now expands its chapter folder and selects it,
  as opening it from the sidebar always did.
- Pressing `E` right after a save could have the scene re-render under the
  new edit, losing what was typed, when the save's own refresh arrived late.
- An image written as a `/repo-asset/...` URL (as in `<img src=...>`) showed
  in the scene but not in the file view, where it was prefixed twice.
- A repository that encrypts files with git-crypt failed to open with
  "'utf-8' codec can't decode byte": the word history read old versions
  straight from git, still encrypted. It now reads them through the
  repository's filters (plain text when the repository is unlocked) and
  skips any that are still not text.
- One file in another encoding (Windows-1252, UTF-16) no longer breaks the
  dashboard. It shows as text, and Proseview declines to save over it rather
  than rewrite it as UTF-8.
- A selection sent to Codex or Claude (Ask, Quick critique and the other
  passes) takes its whole scene along, and an "Attach current" made before
  selecting is no longer dropped. The scene chip can be removed as before.
- A scene with HTML inside a line (`<br>`, `<span>`) opened blank. The HTML
  now shows as text and is saved as written.
- A folder with no `manuscript/` subfolder showed an empty file browser, no
  Analysis numbers for a scene, and refused to create, rename or delete
  files. All of that works now, and a new file can go at the top level, so an
  empty folder can get its first.
- Editing a paragraph that is wrapped at a fixed width (say 80 columns) wrote
  it back as one long line. It keeps its wrapping now, and only the lines
  around the edit change.
- Codex and Claude could not open a conversation about a scene when the
  whole folder is the manuscript.
- A folder without git printed a Python warning in the terminal; it is a
  plain line now. The dashboard says the folder has no git history instead
  of "Git is not available", and Est. Finish says it is counted at your
  daily target.
- The Actionable Insights card had a white border in dark themes.
- With Claude Code not installed, asking for Claude's models was a server
  error rather than "unavailable".

## 0.4.1 — 2026-10-08

### Added

- **Preview a scene as a PDF**: press `P` in the scene view, or choose
  *Preview as PDF…* from its More menu, to open Export on the shareable-PDF
  preview of just that scene.
- The file browser lists images and other files beside the scenes. Images
  show in the file view, text files open read-only, and anything else says
  Proseview cannot open it. None of them count as scenes or go into an export.
- Pressing `E` on a file that cannot be edited, such as an image, says why
  in a short note instead of doing nothing.

### Fixed

- Creating, renaming or deleting in the file browser no longer closes every
  open folder.
- Codex's notice about unknown requirements set by a managed account
  ("Ignoring unknown `features` requirement …") goes to the terminal once
  instead of appearing in the dock on every conversation.

## 0.4.0 — 2026-10-08

### Added

- **Edit notes in the file view**: story-bible pages, plans, and any other
  Markdown file in the book now have an `Edit` button (or press `E`), with `Mod-S`,
  backups, and the same changed-on-disk check as scenes (keep your version,
  or discard it and reload). Frontmatter is kept exactly, and a note with a
  table or raw HTML is edited as plain Markdown so nothing in it is lost.
  Only existing `.md` files inside the book can be saved this way: hidden and
  tooling folders and symlinks are refused. In `--demo`, saves stay in the
  tab. A read-only copy still offers no editing.
- **Modern and Romance** book styles, for the e-book and both PDFs. Modern:
  sans-serif headings, a large numeral for each chapter, no drop cap.
  Romance: chapter titles in a flowing script (Great Vibes, carried inside
  the e-book), numerals framed by florals, a floral mark between scenes. A style of your own can build on any style with
  `extends:`.
- **Front and back matter**: a copyright page (with an optional ISBN), a
  dedication, an "Also by" page, and your own pages from `front-matter/` and
  `back-matter/`, for the whole book and selections of chapters.
- **Smarter quick picks**: tick scenes by status, point of view, character,
  or "changed since" a date, or take the first 50 pages.
- **Export in the live demo**: every step, real previews, and ready-made
  EPUB and PDF downloads of the whole demo book in each style.

- **PDF export.** *Print book (PDF)* lays the book out as a paperback
  interior ready for KDP or IngramSpark: a trim size (5 × 8, 5.25 × 8,
  5.5 × 8.5, 6 × 9 in, or A5), mirrored margins with a gutter sized for the
  page count, running heads, page numbers, and chapters opening on a
  right-hand page. *Shareable PDF* is a Letter or A4 copy with the cover, a
  clickable contents page, bookmarks, and an optional watermark naming the
  reader. Both come from the same book as the EPUB, in the same Classic
  style, and both are in the Export dialog (with a page-spread preview) and
  on the command line (`--format pdf-print`, `pdf-share` or `all`, `--trim`,
  `--paper`, `--watermark`). Nothing else needs installing.
- HTML in a scene is understood in every export instead of being printed as
  text: `<img>` tags (including the dashboard's `/repo-asset/` addresses,
  curly-quoted attributes and tags spread over several lines) become real
  pictures sized by their `width`, `<br>`, `<b>`, `<i>`, `<sup>` and `<sub>`
  keep their meaning, `<p>`/`<div>` are paragraphs and can be centred, and
  any other tag is left out with its text kept.
- The **Manuscript** style: standard submission format for agents and
  editors, with your contact details and the word count on the title page
  (`--style manuscript --contact …`).
- Each PDF is checked after export: the page size, embedded fonts, KDP's
  page limits, and a manuscript's contact details.

- **Export from the dashboard.** An Export button in the top bar opens a
  three-step dialog: tick the chapters and scenes to include (or reorder
  them by dragging), pick the style and whether scene titles show, then fill
  in the title, subtitle, author and cover while a preview shows the styled
  pages. "Export this scene" and "Export this chapter" in the file browser's
  menu and the scene viewer's menu open it with that part already ticked.
  The finished book can be opened, shown in its folder, or downloaded.
- After each export a plain-language check says whether the book is ready
  for Apple Books, Kobo and KDP, or what to fix first: a missing title or
  author, a cover too small or too wide for stores, an image without a
  description. An image that cannot be found names its scene, with a button
  to open it.
- The dashboard remembers the book's details under `export:` in
  `.proseview.yaml`, and `proseview export` uses them as its defaults. New
  `--subtitle` option.

- Export part of the book: one chapter, one scene, several chapters (gaps
  allowed), hand-picked scenes, or a custom order, with `--chapters`,
  `--scenes` and `--order custom`. A single chapter or scene comes without a
  table of contents, and a single scene gets a small header naming the book
  and chapter.
- Saved selections: `--save-selection "Beta readers part 1"` remembers what
  you picked in `.proseview.yaml`, and `--selection` exports it again.
  `--list-selections` shows them.
- The Classic book style: serif body, "Chapter One" openers with a drop cap,
  and a centred break between scenes. Scene titles are hidden by default;
  `--scene-titles` shows them. `--style` takes a folder of your own.
- CI runs EPUBCheck, the validator the stores use, on every selection type.

### Changed

- `proseview export` writes the EPUB itself and no longer needs pandoc.
  `--engine pandoc` keeps the old path for one more release.
- Exports land in `exports/` inside the novel, named after the book and the
  day (`my-novel-2026-10-08.epub`), and the first export adds `exports/` to
  the novel's `.gitignore`. `--output` still writes anywhere.
- The book keeps one identifier, saved under `export:` in `.proseview.yaml`,
  so an e-reader replaces an earlier export instead of adding a second copy.
- The Claude tab's SDK installs as an extra: `pipx install "proseview[claude]"`,
  or `pipx inject proseview claude-agent-sdk` for an existing install. The
  dock gives that command when the SDK is missing.

### Fixed

- Files marked `scene: false` are left out of an export, as the dashboard
  leaves them out.
- `proseview export --output book.epub` makes an EPUB even when the last
  dashboard export was a PDF; a file name that contradicts `--format` is
  refused.
- Manuscript format uses Liberation Serif, which has Times New Roman's
  letter widths, bundled so it is the same on every computer.
- A chapter opening with a one-line paragraph gets small capitals but no drop
  cap, which used to hang into the next paragraph.
- When Claude cannot answer -- an exhausted plan, an API error -- the dock
  says why, instead of "Claude could not finish: success".
- Title pages, headings and the contents get the same curly quotes and
  dashes as the prose ("Alice’s", not "Alice's").
- The Classic drop cap spans exactly two lines; the third line no longer
  steps in around it.
- A single exported chapter or scene passes EPUBCheck: its contents page is
  no longer listed as a landmark outside the reading order.
- Saving a scene or note leaves every block you did not edit exactly as
  written. `[[wikilinks]]`, `> [!note]` callouts, `![[embeds]]`, `-` bullets
  and `_italic_` used to come back escaped or reformatted on every save.

## 0.3.1 — 2026-10-08

### Changed

- Graphite Dark is the default theme. A theme you picked is kept.
- On a phone the dashboard lays out for the screen: the file list starts
  closed, the search and theme menus fit instead of running off the edge, and
  the section tabs scroll in their own strip with the open one in sight.
- A snapshot can describe itself to link previews (`--title`,
  `--description`, `--site-url`, `--preview-image`), and leaves out the
  recent-changes card when the repository has no git history.
- A snapshot no longer offers to edit or delete TODOs and notes, add
  frontmatter, or tick off a frontmatter TODO; none of those can be saved.
- The demo book has TODOs and notes to show, and its first scene's
  frontmatter is back.

### Fixed

- TODO and NOTE comments no longer count as words, and no longer move reading
  time, vocabulary, sentence rhythm, or the goal history. The annotations
  themselves are found and shown as before.

## 0.3.0 — 2026-10-07

### Added

- `proseview snapshot` writes the dashboard as static, read-only files any web
  host can serve. Readers can browse scenes, search, and read the analysis, and
  no paths from your machine are published. With `--demo`, visitors can also
  try edit mode; their saves stay in their browser tab. The
  [live demo](https://ourarash.github.io/proseview/) is built that way.
- Review an agent's file edits after the turn, a change at a time: keep or drop
  each block, side by side or inline. What you keep is written in one step, the
  version it replaces goes to scene history, and the agent is told which edits
  you dropped.
- Save conflicts can be reviewed: when a scene changed on disk while you were
  editing it, compare the two before choosing to overwrite. The replaced text is
  kept in scene history.
- A sidebar file browser for creating, renaming, and moving files and folders to
  the trash, and for copying a file's path.
- Discuss: pick the model and reasoning effort per conversation. Every action is
  worded by a Markdown skill under `.proseview/skills/` that you can edit.
  Claude can now edit files when you ask for a change.
- Quick critique answers as numbered findings, each quoting its line and giving
  a fix.

### Changed

- Works with Codex CLI 0.160. Codex retired the `untrusted` approval policy,
  which now asks before every command, file reads included, so turns run
  `on-request` inside a read-only sandbox: reads need no answer, and a command
  that would write still asks. Paginated conversation history is read a page at
  a time, and a request to type into a running command is shown as one.
- Agent edits no longer stop mid-turn to ask; you review them afterwards.
  Commands and permission requests still ask, and a reading pass such as a
  critique declines any edit.
- Discuss conversations survive moving between files, and the dock says whether
  the agent is still working.

### Removed

- The in-browser terminal. Agents run through the Codex and Claude tabs.

### Fixed

- Switching a list between bullets and numbers no longer fails when the
  selection spans several items.
- The presets menu and the selection menu stay open when the page redraws
  underneath them.
- History offers to open a past conversation as soon as the running turn ends.
