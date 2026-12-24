# Proseview

**A writing studio for novels in plain Markdown.**

[![CI](https://github.com/ourarash/proseview/actions/workflows/ci.yml/badge.svg)](https://github.com/ourarash/proseview/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/proseview)](https://pypi.org/project/proseview/)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-lightgrey)
![license](https://img.shields.io/badge/license-MIT-green)

[Website](https://ourarash.github.io/proseview/) ·
[Try a sample book](https://ourarash.github.io/proseview/demo/#/scene/ch01%2F01-down-the-rabbit-hole.md) ·
[Quick start](#quick-start)

Proseview is a local web app that turns a folder of Markdown scenes into a writing studio in your browser. You read, edit, revise, and publish in clean book typography while your files stay plain `.md` on disk—compatible with Obsidian, VS Code, Vim, and Git. Everything runs locally on your machine with no account, database, or telemetry; AI is optional and stays off until you ask.

![The Proseview dashboard with the file sidebar open on chapter one's scenes: a Progress card with the words against the goal, words a day, the writing streak, days to finish and a writing rhythm chart, beside Pick up where you left off showing the closing lines of the last scene worked on](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/dashboard.png)

> **Try it first:** Browse [*Alice's Adventures in Wonderland*](https://ourarash.github.io/proseview/demo/#/scene/ch01%2F01-down-the-rabbit-hole.md) in the live demo—edit scenes in place, toggle all 13 local prose checks, and explore storylines with nothing to install.

## Quick start

**macOS or Linux** (Terminal):

```bash
curl -LsSf https://ourarash.github.io/proseview/install.sh | sh
```

**Windows** (PowerShell):

```powershell
irm https://raw.githubusercontent.com/ourarash/proseview/main/site/install.ps1 | iex
```

No Python setup or admin password needed (installs via [uv](https://docs.astral.sh/uv/), asks for your book folder, and adds a **Proseview** launcher). Already use Python 3.11+? Install with `pipx install proseview` (use `pipx install "proseview[claude]"` if you want the optional Claude agent tab). Run the installer again to update, or uninstall anytime with `uv tool uninstall proseview` (your book folder is never touched).

```bash
proseview                     # Open your last book (or the book in the current folder)
proseview open                # Pick another book folder
proseview new                 # Start a new book with its first scene
```

Full novel features (chapters, progress, timeline, export) read from `manuscript/` with one folder per chapter and one `.md` file per scene—frontmatter and `.proseview.yaml` are optional. You can also point Proseview at any Markdown folder (such as an Obsidian vault) to read, edit, and search right away. [Layout and frontmatter →](docs/manuscript.md)

## Features

### Write & organize
- **Read like a book, edit in place:** Press `E` to edit directly in the same typography and `Cmd/Ctrl+S` to save, with a side-by-side conflict guard if the file changed in another editor.
- **Quiet source wrapping:** **Tools → Source line breaks** reveals the Markdown file's line endings without reflowing the reader. **Tools → Preview paragraph wrapping…** previews deterministic wrapping, with inline source editing and Undo. Preview, Apply, and Undo stay visible while you scroll; previewing does not change your saved Source line breaks preference. Click a paragraph’s margin number to open its Markdown with actual file line numbers and syntax colors, then click its text to edit it or choose **Rewrap this paragraph**. List ranges open the complete highlighted source, including nested items; use Edit mode to change list structure. Explicit rewrapping also fills short, ragged source lines; the line numbers and syntax colors update while editing. Line ranges are on by default; source break marks are off. Both choices are saved in the book’s `.proseview.yaml`. An optional book preference keeps new and edited paragraphs wrapped on save. Agents can use `proseview format manuscript/ch01/scene.md --check` to preview, or omit `--check` to apply with a backup. Words, paragraph boundaries, inline markup and explicit hard breaks are preserved; unsupported layouts are left as written.
- **Rewrap several scenes:** Choose **Rewrap scenes…** above the scene list or in a scene's **Tools** menu. Select chapters or individual scenes, scan at your preferred source width, and expand each scene's Current/Rewrapped preview before applying. Unsaved drafts and files changed since scanning are left alone. **Undo batch** restores the exact original source, including line endings; it stays available after reopening Proseview and preserves any later edits.
- **Continuous reading & Print layout:** Read the whole manuscript as one continuous book (live-reloading as files change on disk), or preview facing typeset pages with running heads and chapter drops.
- **Story bible, YAML & notes:** Edit character bios, plans, and `.yaml` configs (including `.proseview.yaml`) in place with syntax highlighting, callout boxes (`> [!letter]`), inline `<!-- TODO -->` / `<!-- NOTE -->` markers, and automatic backups.
- **Scene cards:** Overview's **Cards** view shows each scene's one-line `summary:`, POV, place and time, and Goal / Conflict / Outcome. Click any of them to write or change it in place; it saves to that scene's frontmatter.
- **Scene labels & colors:** Tag scenes in frontmatter (`label:`) or from the reading view, customize colors in **Settings → Appearance**, and see them across Overview, Sidebar, continuous reading, and Timeline.
- **Instant search, find and replace:** `Cmd/Ctrl+K` searches your whole project, with scopes for Scenes, Prose, Notes & TODOs, and Files. Search includes unsaved prose in the open scene; jump to it while editing, or choose **Save and open** to save before switching documents. `Cmd/Ctrl+Shift+H` renames a character or fixes a spelling across every scene (and notes, if you like), with each match listed to keep or skip, backups, and one-click undo.
- **Read aloud & typewriter scrolling:** The speaker button reads the scene with highlighted prose. Choose browser voices or an optional macOS `say` / installed Kokoro engine in **Aa → Read aloud**, with paragraph audio played in your browser. [Voices, local engines, and fallback →](docs/read-aloud.md) Toggle the **Typewriter** icon in the edit bar (or **Aa → Typewriter scrolling**) to keep the line you type at one height on screen. A soft highlight follows your writing line. It pauses while you select text and remembers your preference.
- **Pick up where you left off:** After a break, Overview opens on the last scene you worked on, with its closing lines, your latest TODO or NOTE, and its goal and conflict. **Continue writing** drops you into edit mode at that spot, and **Catch me up** asks your agent for a short brief and ideas for the next beat.
- **Privacy screen:** `Cmd/Ctrl+J J` covers the window with a decoy spreadsheet, manually or after an idle timeout ([optional password →](docs/configuration.md#privacy-screen-password)).

![Typing a new closing line into a scene and saving it with Cmd/Ctrl+S, with the word count updating](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-writing.gif)

### Structure & revise
- **13 local prose checks (no AI):** Quiet inline underlines for sticky sentences, echoes, repeated words and openings, passive voice, filter verbs, crutch words, dialogue tags, POV slips, and more.
- **Vocabulary richness (MATTR & MTLD):** Tracks lexical variety against genre ranges ([what the numbers mean →](docs/analytics.md)).
- **Timeline, storylines & characters:** Compare chapter proportions, parallel storyline lanes, reading order vs. story chronology, and character co-occurrence across chapters.
- **Progress, writing rhythm & revision history:** Track word-count goals, daily pace, streaks, and running word totals per scene. Writing rhythm charts your daily words, streaks, a chapter heatmap, and words added and cut (from Proseview's daily record and your Git history), and every scene keeps word deltas by period or commit and automatic backups you can diff and restore.

![The Analysis panel open beside a scene, with four highlight passes switched on from their rows and the matching words marked in the prose](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-highlights.gif)

### Working with an agent (optional)
Proseview has no model of its own and needs no API keys—it connects to the local Codex, Claude, or Antigravity (Gemini) CLI already signed in on your machine, using your existing subscription. Nothing runs until you ask. AI optional. Switch it off completely in Settings. [How AI features work →](docs/ai.md)

- **The Group:** Two or three AI agents (Codex, Claude, or Antigravity) debate the same scene—each focused on story, voice, or continuity—respond to each other, and summarize agreements and suggested edits.
- **Scene reviews & Beat Map:** Run **Quick critique**, **Deepen & layer** (subtext and sensory detail), **Craft review** (McKee, Coyne, Cron, Snyder, King, Lamott), **Comedy review**, or map scene beats along a tension curve.
- **Compare & reversible edits:** Preview suggestions side by side against your prose, apply selected findings or pick among rewrites, and review every agent edit with **Undo all** / **Looks good**.
- **Scene illustrations:** Ask Codex, Antigravity, or Claude for an illustration of a scene in one of six styles; insert the one you like and it saves beside the chapter as a standard Markdown image link.
- **Transparent context & token use:** Choose what each conversation sends with your questions (beat map, full scene, story notes, neighboring scenes) and inspect the tokens each reply used.

![A scene illustration: choosing the Woodcut & Engraving style, Codex drawing Alice at the rabbit-hole, and Insert into scene placing the picture above the chapter's opening](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-illustration.gif)

![The Group tab: three AI agents on Codex, Claude, and Antigravity debating whether a passage in the opening scene should stay](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-room.gif)

### Reading Room
A new tab with one small literary issue a day, the same for every book: a lead story and picks from literary magazines and book news (each with a reason to read it), a craft technique of the day with a flat and a working example and passages from famous books, a writer and quote of the day, and what happened on this day in literature. Articles open in a clean reader, can be saved for later, and can be discussed with your agent without touching your manuscript. When an agent is connected it acts as the curator and explains its picks; without one, the issue is picked by simple rules. You can also follow literary agents on Bluesky and public writing forums (off by default) under **Settings → Reading Room**. Your book's text never leaves your machine for it, and nothing is fetched until you open the tab.

![The Reading Room: today's issue curated by Claude, the lead story opened in the reader, the craft technique of the day with a flat and a working example, and the writer and quote of the day](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-reading-room.gif)

### Publish
- **Print-ready PDF, EPUB3 & Word (`.docx`):** Typeset paperbacks via Typst (bundled—no Pandoc, LaTeX, or Calibre to install) in trim sizes from 5×8 to 6×9 in or A5 with interactive facing-page preview, store-ready EPUB3, and submission-ready `.docx` ([export guide →](docs/export.md)).
- **Read-only web snapshots:** `proseview snapshot` compiles your dashboard into static HTML for beta readers or GitHub Pages.

![The Export dialog's third step: title, author and cover beside a preview of the print book showing two facing pages with running heads and page numbers](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/export-preview.png)

### On your phone
Run `proseview --remote` to keep writing from your phone while Proseview runs on your computer: read the book and scenes, tap a paragraph to add a TODO or note, make quick plain-text edits (voice dictation works), and ask Codex, Claude, or Antigravity about the scene. Drafts stay safe on your phone until you save, with conflict protection so edits made on your computer are never silently overwritten.

1. Install [Tailscale](https://tailscale.com/download) on both devices with the same account, and enable **HTTPS Certificates** under DNS in the Tailscale admin console.
2. Run `proseview --remote`. Proseview prints a private `https://….ts.net` address and shows a scannable QR code in **Settings**.

Access is limited to your private Tailscale network—no extra accounts, passwords, or pairing. Your computer stays awake while remote mode is running (lid open). To revoke a lost phone, remove it in the Tailscale admin console.

<img src="https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-phone.gif" width="300" alt="Proseview on a phone: Continue reading opens the first scene, a tapped paragraph gets a TODO from the + TODO / Note sheet, Quick edit adds a sentence and saves it, and Ask opens the chat">

<details>
<summary>More screenshots (Read the book, Analysis, Timeline, Beat Map, Reviews, Agents, Search, Export)</summary>

**Read the book**

![Read the book: the opening of the demo manuscript as one continuous text, with the progress and chapter bar along the bottom](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/read-the-book.png)

**Analysis**

![The Analysis tab: What stands out, in plain sentences that name the scenes, above a chart of how many scenes each character is in, chapter by chapter](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/analytics.png)

**Timeline**

![The Timeline tab showing chapter proportion, words per scene, three storyline lanes, and reading order against story order, with a scene card on hover](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-timeline.gif)

**Beat Map**

![The Beats tab beside the opening scene: a tension line across five beats, the first beat open to its moments, and the chosen moment's sentence marked in the prose](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-beatmap.gif)

**Scene reviews**

![A Quick critique on Codex: findings with the quoted passage, the reason and a replacement; Compare showing one suggestion against the current passage; two findings ticked, one with a note; Prepare request filling in "Apply items 1, 2"; and Codex's saved edit with Undo all and Looks good](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-review.gif)

**Agents**

![The Codex and Claude tabs answering the same question about a scene in separate conversations, with each answer staying in its own tab](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-agents.gif)

**Search**

![The search palette open over a scene, showing file, scene, and prose matches grouped by kind](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-search.gif)

**Export formats**

![The Export dialog's second step: format cards for E-book, Print book, Shareable PDF and All formats, the print book's trim size and right-hand chapter option, and thumbnails of the Classic, Modern and Romance styles](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/export-formats.png)

*Screenshots use the bundled public-domain demo book ([fixtures/demo-book](fixtures/demo-book/README.md)).*

</details>

<details>
<summary>Shortcuts, CLI commands, desktop app & snapshots</summary>

### Everyday shortcuts

| Key | Action |
| :--- | :--- |
| `E` | Edit the open scene or file |
| `Cmd/Ctrl+S` | Save edits and return to reading |
| `Cmd/Ctrl+K` | Search scenes, notes, and prose |
| `Cmd/Ctrl+Shift+H` | Find and replace across the book |
| `R` | Start / pause / resume reading aloud in scene reading mode; click a paragraph first to choose the start |
| `Esc` | Stop reading aloud |
| `Cmd/Ctrl+J J` | Cover / uncover with the privacy screen |
| `P` / `A` | Polish / ask an agent about selected prose |
| `X` | Open Export |
| `F` / `Shift+F` | Focus layout / Fullscreen |

### CLI commands

| Command | Description |
| :--- | :--- |
| `proseview serve` | Start the local server (default) and open your last book |
| `proseview open` | Choose a book folder (or pass one) and open it |
| `proseview new` | Start a new book with its first scene |
| `proseview export` | Export EPUB, print/share PDF, or `.docx` |
| `proseview snapshot` | Build a read-only static site (`--demo` enables browser-only edits) |
| `proseview roster` | Suggest character names found in the manuscript |
| `proseview privacy-password` | Set or change the privacy screen password |
| `proseview init` | Create a starter `.proseview.yaml` |
| `proseview reading-room build` | Build today's Reading Room issue without starting the server |
| `proseview --remote` | Also open Proseview on your phone over Tailscale |
| `proseview --open` | Also open the printed link in your default browser |

### Open as a desktop app
In Chrome or Edge, click the install icon in the address bar to open `http://localhost:7842` in its own Dock/taskbar window (start `proseview` first). The app window has back and reload buttons in its title bar, and opens several Proseview tabs in one window where Chrome supports tabbed apps (ChromeOS, or desktop Chrome with `chrome://flags/#enable-desktop-pwas-tab-strip` on).

</details>

## Documentation

- [Manuscript layout and frontmatter](docs/manuscript.md)
- [Configuration reference (`.proseview.yaml`)](docs/configuration.md)
- [Working with AI](docs/ai.md)
- [What the numbers mean](docs/analytics.md)
- [Exporting: EPUB, PDF and Word](docs/export.md)

## Development

Proseview is actively developed (see [plans/roadmap.md](plans/roadmap.md)). Known gap: the `$` skill picker on the Claude tab lists only Codex's skills.

Reusable source highlighting and textarea controls are documented in
[Shared source highlighting and editing](docs/source-editing.md).

```bash
pip install -e ".[dev]"
pytest

# Browser E2E tier
pip install -e ".[e2e]"
python -m playwright install chromium
pytest -m e2e_browser
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Licensed under [MIT](LICENSE).
