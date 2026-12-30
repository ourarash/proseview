# Proseview

**A writing studio for novels in plain Markdown.**

[![CI](https://github.com/ourarash/proseview/actions/workflows/ci.yml/badge.svg)](https://github.com/ourarash/proseview/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/proseview)](https://pypi.org/project/proseview/)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux%20%7C%20Windows-lightgrey)
![license](https://img.shields.io/badge/license-MIT-green)

[Website](https://ourarash.github.io/proseview/) ·
[Try a sample book](https://ourarash.github.io/proseview/demo/#/scene/ch01%2F01-down-the-rabbit-hole.md) ·
[Install](#install)

Proseview turns a folder of Markdown scenes into a writing studio in your browser. You read and edit your novel in clean book typography, see its structure and progress at a glance, and export a print-ready paperback or e-book. Your files stay plain `.md` on disk, so they keep working with Obsidian, VS Code, Git, or any other editor.

![Proseview's Overview: the activity bar on the left, the file browser open on chapter one, a Progress card with words against the goal and the writing streak, and Pick up where you left off showing the last scene worked on](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/dashboard.png)

## Why Proseview

- **Your book stays yours.** One folder per chapter, one Markdown file per scene. No database, no import, no lock-in.
- **Local and private.** It runs on your computer, with no account, server, or telemetry.
- **Built for revision.** Prose checks, story structure, and revision history sit next to the page you are writing on.
- **AI only when you ask.** Proseview has no model of its own. It can use the Codex, Claude, or Antigravity CLI you already have, and one switch turns every AI feature off.

> **Try it without installing:** open [*Alice's Adventures in Wonderland*](https://ourarash.github.io/proseview/demo/#/scene/ch01%2F01-down-the-rabbit-hole.md) in the live demo.

## Install

**macOS or Linux**

```bash
curl -LsSf https://ourarash.github.io/proseview/install.sh | sh
```

**Windows** (PowerShell)

```powershell
irm https://raw.githubusercontent.com/ourarash/proseview/main/site/install.ps1 | iex
```

The installer needs no Python setup or admin password. It installs Proseview with [uv](https://docs.astral.sh/uv/) and adds a **Proseview** launcher. On first launch, explore an editable local copy of *Alice’s Adventures in Wonderland*, open your own book, or start a new one. To return to Alice, use **Settings → Open another book**. Run the installer again to update. If you already use Python 3.11 or later, `pipx install proseview` works too.

```bash
proseview         # Open your last book, or the book in this folder
proseview open    # Choose another book folder
proseview new     # Start a new book with its first scene
```

Proseview prints a link such as `http://localhost:7842`; open it in your browser. A book is a `manuscript/` folder with a subfolder per chapter and a `.md` file per scene. Frontmatter is optional, and any other Markdown folder, such as an Obsidian vault, opens for reading, editing, and search. See [manuscript layout](docs/manuscript.md).

## What you can do

### Write

- **Edit on the page.** Press `E` to edit in the same typography you read in, and `Cmd/Ctrl+S` to save. If the file changed in another editor, Proseview shows both versions before saving.
- **Find anything.** `Cmd/Ctrl+K` searches scenes, prose, notes, and files. `Cmd/Ctrl+Shift+H` replaces a name or spelling across the book, match by match, with undo.
- **Stay in flow.** Typewriter scrolling, read aloud, focus and fullscreen layouts, and a privacy screen (`Cmd/Ctrl+J J`).
- **Never lose a draft.** Every save keeps a backup you can compare and restore, alongside your Git history.

![Typing a new closing line into a scene and saving it with Cmd/Ctrl+S, with the word count updating](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-writing.gif)

### Revise

- **13 prose checks, no AI.** Sticky sentences, echoes, repeated openings, passive voice, filter verbs, crutch words, dialogue tags, POV slips, and more, as quiet underlines you step through one by one.
- **Book-wide analysis.** Repeated words, dialogue share, sentence rhythm, vocabulary richness, and which characters appear where. [What the numbers mean](docs/analytics.md).
- **Progress you can see.** Word goals, daily pace, streaks, and a writing rhythm chart from your saves and Git history.

![The Analysis pane beside a scene, with four prose checks switched on and the matching words marked in the prose](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-highlights.gif)

### Plan and structure

- **Outline** lists every chapter and scene with its summary, POV, and goal, as a table, cards, or a board. Edit a card and it saves to that scene's frontmatter.
- **Timeline** shows storylines side by side, and reading order against story order.
- **Tasks** gathers every `TODO` and note left in your scenes. **Plans** hold the bigger changes your book needs, across chapters, as Markdown files in your book.

![The Outline view as a board: a column for each chapter, with a card for each scene showing its goal and word count](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/outline.png)

### Work with an agent (optional)

Proseview connects to the Codex, Claude, or Antigravity CLI already signed in on your computer, using your existing subscription. It needs no API keys, and nothing is sent until you ask. [How AI features work](docs/ai.md).

- **Scene reviews** you can preview side by side and apply selectively, with **Undo all** for every agent edit.
- **Beat Map, Arcs, and Links** chart a scene's tension, how characters change across the book, and where setups pay off.
- **The Group** lets two or three agents debate a scene, each focused on story, voice, or continuity.
- **Scene illustrations** in six styles, saved beside the chapter as ordinary Markdown images.

![A Quick critique on Codex: findings that quote a passage and suggest a replacement, Compare against the current text, two findings applied, and Undo all or Looks good on the saved edit](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-review.gif)

### Publish

Export a typeset paperback PDF (5×8 to 6×9 in, or A5) with a facing-page preview, a store-ready EPUB3, or a submission-ready Word file. Typst is bundled, so there is no Pandoc, LaTeX, or Calibre to install. `proseview snapshot` builds a read-only website of your book for beta readers. [Export guide](docs/export.md).

![The Export dialog's book details step beside a preview of two facing print pages with running heads and page numbers](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/export-preview.png)

### And more

- **Write from your phone.** `proseview --remote` opens your book on your phone over your private [Tailscale](https://tailscale.com/download) network for reading, notes, quick edits, and voice dictation.
- **Inspiration.** A short daily read for writers: essays from literary magazines, a craft technique with examples, and a writer to discover. Your manuscript is never sent anywhere for it.
- **Desktop app.** In Chrome or Edge, use the install icon in the address bar to open Proseview in its own window.

<details>
<summary>More screenshots</summary>

**The Group**

![The Group: three agents on Codex, Claude, and Antigravity debating whether a passage in the opening scene should stay](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-room.gif)

**Beat Map**

![The Beats tab beside the opening scene: a tension line across five beats, with the chosen moment's sentence marked in the prose](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-beatmap.gif)

**Agents**

![The Codex and Claude tabs answering the same question about a scene in separate conversations](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-agents.gif)

**Scene illustrations**

![Choosing the Woodcut and Engraving style, Codex drawing Alice at the rabbit-hole, and Insert into scene placing the picture above the chapter's opening](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-illustration.gif)

**Timeline**

![The Timeline view: chapter proportions, words per scene, storyline lanes, and reading order against story order](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-timeline.gif)

**Search**

![The search palette open over a scene, with file, scene, and prose matches grouped by kind](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-search.gif)

**Inspiration**

![Inspiration: today's issue, the lead story opened in the reader, the craft technique of the day, and the writer and quote of the day](https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-reading-room.gif)

**On your phone**

<img src="https://raw.githubusercontent.com/ourarash/proseview/main/docs/images/demo-phone.gif" width="300" alt="Proseview on a phone: Continue reading opens the first scene, a tapped paragraph gets a TODO, Quick edit adds a sentence and saves it, and Ask opens the chat">

*Screenshots use the bundled public-domain demo book ([fixtures/demo-book](fixtures/demo-book/README.md)).*

</details>

<details>
<summary>Keyboard shortcuts and CLI commands</summary>

| Key | Action |
| :--- | :--- |
| `E` | Edit the open scene or file |
| `Cmd/Ctrl+S` | Save and return to reading |
| `Cmd/Ctrl+K` | Search the book |
| `Cmd/Ctrl+Shift+H` | Find and replace across the book |
| `B` | Show or hide the file browser |
| `R` / `Esc` | Read aloud / stop |
| `P` / `A` | Polish / ask an agent about selected prose |
| `X` | Export |
| `F` / `Shift+F` | Focus layout / fullscreen |
| `Cmd/Ctrl+J J` | Privacy screen |
| `Option/Alt`+right-click | Chrome's own menu in the file browser |

| Command | Description |
| :--- | :--- |
| `proseview` | Start Proseview and open your last book |
| `proseview open` / `new` | Open another book / start a new one |
| `proseview export` | Export EPUB, PDF, or Word from the command line |
| `proseview snapshot` | Build a read-only website of the book |
| `proseview format` | Rewrap a scene's source lines without changing its prose |
| `proseview --remote` | Also open Proseview on your phone over Tailscale |
| `proseview --open` | Also open the link in your browser |

Run `proseview --help` for the rest.

</details>

## Documentation

- [Manuscript layout and frontmatter](docs/manuscript.md)
- [Configuration (`.proseview.yaml`)](docs/configuration.md)
- [Working with AI](docs/ai.md)
- [What the numbers mean](docs/analytics.md)
- [Exporting EPUB, PDF, and Word](docs/export.md)
- [Read aloud voices and engines](docs/read-aloud.md)
- [Changelog](CHANGELOG.md) and [roadmap](plans/roadmap.md)

## Contributing

```bash
pip install -e ".[dev]"
pytest
```

Browser tests: `pip install -e ".[e2e]"`, `python -m playwright install chromium`, then `pytest -m e2e_browser`. See [CONTRIBUTING.md](CONTRIBUTING.md).

Proseview is open source under the [MIT license](LICENSE).
