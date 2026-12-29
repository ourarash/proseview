#!/usr/bin/env python3
"""Generate four realistic Obsidian test vaults from the demo Alice manuscript.

Source material comes from ``fixtures/demo-book/`` (public-domain *Alice's
Adventures in Wonderland*, 1865). By default the vaults are written outside
this repository to ``~/github/proseview-test-vaults/`` so the Git-backed
vaults have their own clean repositories and Obsidian workspace writes never
dirty Proseview's worktree.

Usage:
    python3 scripts/make_obsidian_test_vaults.py
    python3 scripts/make_obsidian_test_vaults.py --force
    python3 scripts/make_obsidian_test_vaults.py --out /path/to/dir --only 01-longform-vault
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import struct
import subprocess
import zlib
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_BOOK = REPO_ROOT / "fixtures" / "demo-book"
DEMO_MANUSCRIPT = DEMO_BOOK / "manuscript"
DEMO_CHARACTERS = DEMO_BOOK / "story-bible" / "characters"
DEFAULT_OUT = Path.home() / "github" / "proseview-test-vaults"

VAULT_NAMES = (
    "01-longform-vault",
    "02-flat-chapters-vault",
    "03-nested-parts-vault",
    "04-big-everything-vault",
)

FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.DOTALL)
INVALID_FILENAME_CHARS_RE = re.compile(r'[?:/\\*"<>|]+')

CHARACTER_ALIASES: dict[str, list[str]] = {
    "Alice": ["Alice Liddell", "Little Alice"],
    "Cheshire Cat": ["The Cat", "Cheshire"],
    "Mad Hatter": ["Hatter", "The Hatter"],
    "Queen of Hearts": ["Queen", "The Queen"],
    "White Rabbit": ["Rabbit", "The Rabbit"],
}


@dataclass(frozen=True)
class Scene:
    chapter_num: int
    scene_num: int
    chapter_folder: str
    chapter_title: str
    title: str
    status: str
    thread: str
    where: str
    when: str
    pov: str
    characters: list[str]
    goal: str
    conflict: str
    outcome: str
    body: str


def _parse_simple_yaml(raw: str) -> dict[str, object]:
    """Minimal YAML subset parser matching demo-book frontmatter."""
    data: dict[str, object] = {}
    current_list_key: str | None = None
    for line in raw.splitlines():
        if not line.strip():
            continue
        stripped = line.lstrip()
        if stripped.startswith("- ") and current_list_key is not None:
            item = stripped[2:].strip().strip("\"'")
            existing = data.get(current_list_key)
            if isinstance(existing, list):
                existing.append(item)
            continue
        current_list_key = None
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not value:
            data[key] = []
            current_list_key = key
        else:
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            data[key] = value
    return data


def _strip_leading_h1(body: str) -> str:
    lines = body.splitlines()
    idx = 0
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines) and lines[idx].lstrip().startswith("# "):
        idx += 1
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    return "\n".join(lines[idx:]).rstrip() + "\n"


def _clean_chapter_title(raw_chapter: str) -> str:
    # "I. Down the Rabbit-Hole" -> "Down the Rabbit-Hole"
    return re.sub(r"^[IVXLCDM]+\.\s*", "", raw_chapter).strip()


def sanitize_filename(name: str) -> str:
    """Keep readable titles with spaces while stripping cross-platform reserved chars."""
    cleaned = INVALID_FILENAME_CHARS_RE.sub("", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned or "Untitled"


def yaml_quote(value: str) -> str:
    """Double-quote a YAML scalar safely."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _canonical_character_name(name: str) -> str:
    if name == "Queen Of Hearts":
        return "Queen of Hearts"
    return name


def load_scenes() -> list[Scene]:
    if not DEMO_MANUSCRIPT.is_dir():
        raise FileNotFoundError(f"Demo manuscript not found: {DEMO_MANUSCRIPT}")
    scenes: list[Scene] = []
    chapter_dirs = sorted(p for p in DEMO_MANUSCRIPT.iterdir() if p.is_dir())
    for ch_idx, ch_dir in enumerate(chapter_dirs, start=1):
        md_files = sorted(ch_dir.glob("*.md"))
        for sc_idx, md_path in enumerate(md_files, start=1):
            raw = md_path.read_text(encoding="utf-8")
            match = FRONTMATTER_RE.match(raw)
            if match:
                fm = _parse_simple_yaml(match.group(1))
                body_raw = raw[match.end():]
            else:
                fm = {}
                body_raw = raw
            title = str(fm.get("title") or md_path.stem)
            chapter_raw = str(fm.get("chapter") or ch_dir.name)
            chars_raw = fm.get("characters", [])
            characters = (
                [str(c) for c in chars_raw]
                if isinstance(chars_raw, list)
                else ([str(chars_raw)] if chars_raw else [])
            )
            scenes.append(
                Scene(
                    chapter_num=ch_idx,
                    scene_num=sc_idx,
                    chapter_folder=ch_dir.name,
                    chapter_title=_clean_chapter_title(chapter_raw),
                    title=title,
                    status=str(fm.get("status") or "drafted"),
                    thread=str(fm.get("thread") or ""),
                    where=str(fm.get("where") or ""),
                    when=str(fm.get("when") or ""),
                    pov=str(fm.get("pov") or ""),
                    characters=characters,
                    goal=str(fm.get("goal") or ""),
                    conflict=str(fm.get("conflict") or ""),
                    outcome=str(fm.get("outcome") or ""),
                    body=_strip_leading_h1(body_raw),
                )
            )
    return scenes


def load_characters() -> dict[str, tuple[dict[str, object], str]]:
    chars: dict[str, tuple[dict[str, object], str]] = {}
    for md_path in sorted(DEMO_CHARACTERS.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8")
        match = FRONTMATTER_RE.match(raw)
        if match:
            fm = _parse_simple_yaml(match.group(1))
            body_raw = raw[match.end():]
        else:
            fm = {}
            body_raw = raw
        name = _canonical_character_name(str(fm.get("name") or md_path.stem))
        chars[name] = (fm, _strip_leading_h1(body_raw).strip())
    return chars


def group_by_chapter(scenes: list[Scene]) -> dict[int, list[Scene]]:
    grouped: dict[int, list[Scene]] = {}
    for sc in scenes:
        grouped.setdefault(sc.chapter_num, []).append(sc)
    return grouped


def make_png_bytes(width: int = 96, height: int = 64, bg: tuple[int, int, int] = (46, 54, 72)) -> bytes:
    """Create a tiny valid RGB PNG with a simple border and diagonal accent."""
    accent = (218, 178, 104)
    border = (120, 140, 170)
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # filter type 0 (None)
        for x in range(width):
            if x < 3 or x >= width - 3 or y < 3 or y >= height - 3:
                r, g, b = border
            elif abs(x * height - y * width) < width * 2:
                r, g, b = accent
            else:
                r, g, b = bg
            raw_rows.extend((r, g, b))

    def chunk(kind: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_obsidian_config(
    vault: Path,
    *,
    community_plugins: list[str] | None = None,
    active_file: str | None = None,
) -> None:
    obs = vault / ".obsidian"
    obs.mkdir(parents=True, exist_ok=True)
    app_json = {
        "alwaysUpdateLinks": True,
        "newLinkFormat": "shortest",
        "useMarkdownLinks": False,
        "attachmentFolderPath": "Attachments",
    }
    core_plugins = [
        "file-explorer",
        "global-search",
        "switcher",
        "graph",
        "backlink",
        "outgoing-link",
        "tag-pane",
        "page-preview",
        "daily-notes",
        "templates",
        "command-palette",
        "word-count",
        "outline",
    ]
    workspace = {
        "main": {
            "id": "main-root",
            "type": "split",
            "children": [
                {
                    "id": "main-tabs",
                    "type": "tabs",
                    "children": [
                        {
                            "id": "leaf-1",
                            "type": "leaf",
                            "state": {
                                "type": "markdown",
                                "state": {"file": active_file or "", "mode": "source"},
                            },
                        }
                    ],
                }
            ],
            "direction": "vertical",
        },
        "active": "leaf-1",
        "lastOpenFiles": [active_file] if active_file else [],
    }
    write_text(obs / "app.json", json.dumps(app_json, indent=2) + "\n")
    write_text(obs / "core-plugins.json", json.dumps(core_plugins, indent=2) + "\n")
    write_text(obs / "workspace.json", json.dumps(workspace, indent=2) + "\n")
    if community_plugins is not None:
        write_text(obs / "community-plugins.json", json.dumps(community_plugins, indent=2) + "\n")


def git_run(repo: Path, args: list[str], *, env_extra: dict[str, str] | None = None) -> None:
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    subprocess.run(
        ["git", *args],
        cwd=repo,
        env=env,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def init_git_repo(vault: Path) -> None:
    write_text(vault / ".gitignore", ".obsidian/workspace.json\n.obsidian/workspace-mobile.json\n.DS_Store\n")
    git_run(vault, ["init", "-b", "main"])
    git_run(vault, ["config", "user.name", "Alice Author"])
    git_run(vault, ["config", "user.email", "alice@example.invalid"])


def git_commit_days_ago(vault: Path, message: str, days_ago: int, hour: int = 19) -> None:
    stamp = (
        dt.datetime.now(dt.timezone.utc)
        .replace(hour=hour, minute=15, second=0, microsecond=0)
        - dt.timedelta(days=days_ago)
    )
    iso = stamp.isoformat()
    git_run(vault, ["add", "-A"])
    git_run(
        vault,
        ["commit", "-m", message],
        env_extra={"GIT_AUTHOR_DATE": iso, "GIT_COMMITTER_DATE": iso},
    )


def _inject_obsidian_syntax_longform(sc: Scene) -> str:
    body = sc.body
    if sc.chapter_num == 1 and sc.scene_num == 1:
        body = body.replace("a White Rabbit", "a [[White Rabbit]]", 1)
        body = body.replace(
            "In another moment down went Alice after it",
            "![[wonderland-map.png]]\n\n%% TODO: check Alice's height here %%\n\nIn another moment down went Alice after it",
            1,
        )
        body += (
            "\n%%\n"
            "Editor note: tighten the fall?\n"
            "It runs a little long before she lands.\n"
            "%%\n\n"
            "> [!note] Continuity\n"
            "> Keep the [[White Rabbit|rabbit's]] pocket watch consistent with the trial.\n\n"
            "- [ ] Verify rabbit's pocket-watch continuity\n"
        )
    elif sc.chapter_num == 2 and sc.scene_num == 1:
        body = re.sub(
            r"curiouser and curiouser",
            "==curiouser and curiouser==",
            body,
            count=1,
            flags=re.IGNORECASE,
        )
        body += "\n> [!tip] Voice check\n> Keep the exclamation cadence light.\n"
    elif sc.chapter_num == 6 and sc.scene_num == 4:
        body = body.replace("the Cheshire Cat", "[[Cheshire Cat|the Cat]]", 1)
    elif sc.chapter_num == 7 and sc.scene_num == 1:
        body = body.replace("the Hatter", "[[Mad Hatter|the Hatter]]", 1)
    elif sc.chapter_num == 8 and sc.scene_num == 2:
        body = body.replace("the Queen", "[[Queen of Hearts|the Queen]]", 1)
    return body


def build_longform_vault(vault: Path, scenes: list[Scene], characters: dict[str, tuple[dict[str, object], str]]) -> None:
    """Vault 1: Non-Git Longform v2 plugin vault with flat unnumbered scenes."""
    book_dir = vault / "Alice in Wonderland"
    chapters = group_by_chapter(scenes)

    # Check filename uniqueness across all 39 scenes.
    seen_names: dict[str, int] = {}
    scene_stems: list[str] = []
    for sc in scenes:
        stem = sanitize_filename(sc.title)
        count = seen_names.get(stem, 0) + 1
        seen_names[stem] = count
        if count > 1:
            stem = f"{stem} ({count})"
        scene_stems.append(stem)

    # Build Longform v2 nested YAML scenes list (first scene of each chapter as parent).
    scene_lines: list[str] = []
    idx = 0
    for ch_num in sorted(chapters):
        ch_scenes = chapters[ch_num]
        ch_stems = scene_stems[idx:idx + len(ch_scenes)]
        idx += len(ch_scenes)
        scene_lines.append(f"    - {yaml_quote(ch_stems[0])}")
        if len(ch_stems) > 1:
            for c_i, child_stem in enumerate(ch_stems[1:]):
                prefix = "    - - " if c_i == 0 else "      - "
                scene_lines.append(f"{prefix}{yaml_quote(child_stem)}")

    index_md = (
        "---\n"
        "longform:\n"
        "  format: scenes\n"
        "  title: Alice's Adventures in Wonderland\n"
        "  workflow: Default Workflow\n"
        "  sceneFolder: /\n"
        "  scenes:\n"
        + "\n".join(scene_lines)
        + "\n"
        "  ignoredFiles:\n"
        '    - "Scratch Notes"\n'
        '    - "Cut Opening"\n'
        "---\n\n"
        "# Alice's Adventures in Wonderland\n\n"
        "Longform v2 project index. Scene reading order and chapter nesting live in\n"
        "the `longform:` YAML block above; scene files in this folder have no numeric\n"
        "prefixes.\n"
    )
    write_text(book_dir / "Index.md", index_md)

    for sc, stem in zip(scenes, scene_stems):
        body = _inject_obsidian_syntax_longform(sc)
        fm_chars = "\n".join(f"  - {c}" for c in sc.characters)
        scene_md = (
            "---\n"
            f"title: {yaml_quote(sc.title)}\n"
            f"status: {sc.status}\n"
            f"pov: {sc.pov}\n"
            f"where: {yaml_quote(sc.where)}\n"
            "characters:\n"
            f"{fm_chars}\n"
            "---\n\n"
            f"{body}"
        )
        write_text(book_dir / f"{stem}.md", scene_md)

    write_text(
        book_dir / "Scratch Notes.md",
        "# Scratch Notes\n\n"
        "Listed in `Index.md` under `ignoredFiles`.\n"
        "Should NOT be counted as a manuscript scene or in book word count.\n\n"
        "- [ ] Ask beta reader if the Pool of Tears drags\n"
        "- Remember to cross-check [[White Rabbit]] timing.\n",
    )
    write_text(
        book_dir / "Cut Opening.md",
        "# Cut Opening\n\n"
        "An alternate opening cut during draft two and added to `ignoredFiles`.\n\n"
        "Alice tried reading over her sister's shoulder for nearly ten minutes before\n"
        "giving up entirely and wandering toward the hedge.\n",
    )

    for name, (fm, body) in characters.items():
        aliases = CHARACTER_ALIASES.get(name, [])
        alias_yaml = "[" + ", ".join(yaml_quote(a) for a in aliases) + "]"
        role = fm.get("role", "")
        write_text(
            vault / "Characters" / f"{name}.md",
            "---\n"
            f"name: {yaml_quote(name)}\n"
            f"role: {yaml_quote(str(role))}\n"
            f"aliases: {alias_yaml}\n"
            "---\n\n"
            f"# {name}\n\n"
            f"{body}\n\n"
            "## Connections\n\n"
            "- Lives/appears in [[Wonderland]]\n",
        )

    write_text(
        vault / "World" / "Wonderland.md",
        "---\n"
        "type: setting\n"
        "aliases: [Underground]\n"
        "---\n\n"
        "# Wonderland\n\n"
        "Reached via the tunnel beneath [[The Riverbank]]. Ruled loudly by the\n"
        "[[Queen of Hearts]], with croquet held at [[Queen's Croquet-Ground]].\n",
    )
    write_text(
        vault / "World" / "The Riverbank.md",
        "---\n"
        "type: location\n"
        "---\n\n"
        "# The Riverbank\n\n"
        "Warm afternoon setting where [[Alice]] spots the [[White Rabbit]] before\n"
        "dropping into [[Wonderland]].\n",
    )
    write_text(
        vault / "World" / "Queen's Croquet-Ground.md",
        "---\n"
        "type: location\n"
        "---\n\n"
        "# Queen's Croquet-Ground\n\n"
        "Flamingo mallets and hedgehog balls. Home court of the [[Queen of Hearts]]\n"
        "in [[Wonderland]].\n",
    )

    attach = vault / "Attachments" / "wonderland-map.png"
    attach.parent.mkdir(parents=True, exist_ok=True)
    attach.write_bytes(make_png_bytes(120, 80, bg=(42, 60, 74)))

    write_obsidian_config(
        vault,
        community_plugins=["longform"],
        active_file="Alice in Wonderland/Index.md",
    )


def build_flat_chapters_vault(vault: Path, scenes: list[Scene]) -> None:
    """Vault 2: Git-backed flat one-file-per-chapter vault with no frontmatter."""
    chapters = group_by_chapter(scenes)
    book_dir = vault / "Book"
    init_git_repo(vault)

    write_text(
        vault / "Notes" / "Characters.md",
        "# Characters\n\n"
        "- Alice — pragmatic seven-year-old protagonist\n"
        "- White Rabbit — always late, pocket watch\n"
        "- Cheshire Cat — grins and vanishes\n"
        "- Mad Hatter — stuck at six o'clock\n"
        "- Queen of Hearts — shouts first, investigates later\n",
    )
    write_text(
        vault / "Notes" / "Plot Ideas.md",
        "# Plot Ideas\n\n"
        "- [ ] Check if Chapter 10–12 pacing accelerates cleanly\n"
        "- [ ] Keep trial callbacks tight\n",
    )
    write_text(
        vault / "Templates" / "Chapter Template.md",
        "# Chapter {{number}}: {{title}}\n\n"
        "Opening line...\n\n"
        "***\n\n"
        "Next scene...\n",
    )

    def write_chapter_file(ch_num: int, ch_scenes: list[Scene]) -> None:
        title = ch_scenes[0].chapter_title
        combined = "\n\n***\n\n".join(sc.body.strip() for sc in ch_scenes)
        write_text(book_dir / f"Chapter {ch_num}.md", f"# Chapter {ch_num}: {title}\n\n{combined}\n")

    write_obsidian_config(vault, active_file="Book/Chapter 1.md")

    for ch_num in range(1, 5):
        write_chapter_file(ch_num, chapters[ch_num])
    git_commit_days_ago(vault, "Draft chapters 1-4", days_ago=10, hour=18)

    for ch_num in range(5, 9):
        write_chapter_file(ch_num, chapters[ch_num])
    git_commit_days_ago(vault, "Draft chapters 5-8", days_ago=7, hour=20)

    for ch_num in range(9, 13):
        write_chapter_file(ch_num, chapters[ch_num])
    git_commit_days_ago(vault, "Draft chapters 9-12", days_ago=4, hour=21)

    # Small revision commit so git diff & history have a realistic polish step.
    ch1_path = book_dir / "Chapter 1.md"
    ch1_text = ch1_path.read_text(encoding="utf-8")
    ch1_text = ch1_text.replace("very sleepy and stupid", "drowsy and impatient", 1)
    write_text(ch1_path, ch1_text)
    write_text(
        vault / "Notes" / "Plot Ideas.md",
        "# Plot Ideas\n\n"
        "- [x] Check opening energy in Chapter 1\n"
        "- [ ] Check if Chapter 10–12 pacing accelerates cleanly\n"
        "- [ ] Keep trial callbacks tight\n",
    )
    git_commit_days_ago(vault, "Polish Chapter 1 opening and update plot notes", days_ago=1, hour=17)


def _part_for_chapter(ch_num: int) -> str:
    if ch_num <= 4:
        return "Part 1 - Down the Hole"
    if ch_num <= 8:
        return "Part 2 - Wonderland"
    return "Part 3 - The Court"


def _part_tag(ch_num: int) -> str:
    if ch_num <= 4:
        return "part-1"
    if ch_num <= 8:
        return "part-2"
    return "part-3"


def build_nested_parts_vault(vault: Path, scenes: list[Scene], characters: dict[str, tuple[dict[str, object], str]]) -> None:
    """Vault 3: Git-backed 3-level Part/Chapter/Scene vault with Obsidian Properties."""
    init_git_repo(vault)

    for name, (fm, body) in characters.items():
        aliases = CHARACTER_ALIASES.get(name, [])
        alias_yaml = "[" + ", ".join(yaml_quote(a) for a in aliases) + "]"
        extra = ""
        if name == "Alice":
            extra = "\n## Personality\n\nCurious, polite, and stubbornly logical even when Wonderland refuses to cooperate.\n"
        write_text(
            vault / "Characters" / f"{name}.md",
            "---\n"
            f"name: {yaml_quote(name)}\n"
            f"role: {yaml_quote(str(fm.get('role', '')))}\n"
            f"aliases: {alias_yaml}\n"
            "---\n\n"
            f"# {name}\n\n"
            f"{body}\n"
            f"{extra}",
        )

    attach = vault / "Attachments" / "rabbit-watch.png"
    attach.parent.mkdir(parents=True, exist_ok=True)
    attach.write_bytes(make_png_bytes(96, 96, bg=(70, 52, 44)))

    write_obsidian_config(
        vault,
        active_file="Novel/Part 1 - Down the Hole/Chapter 1/Scene 1 - Down the Rabbit-Hole.md",
    )

    chapters = group_by_chapter(scenes)
    parts_commits = [
        (range(1, 5), "Add Part 1 - Down the Hole (Chapters 1-4)", 9),
        (range(5, 9), "Add Part 2 - Wonderland (Chapters 5-8)", 5),
        (range(9, 13), "Add Part 3 - The Court (Chapters 9-12)", 2),
    ]

    for ch_range, commit_msg, days_ago in parts_commits:
        for ch_num in ch_range:
            part_dir = _part_for_chapter(ch_num)
            for sc in chapters[ch_num]:
                stem = f"Scene {sc.scene_num} - {sanitize_filename(sc.title)}"
                pov_link = f"[[{sc.pov}]]" if sc.pov else ""
                char_links = [f"[[{c}]]" for c in sc.characters]
                tags = ["draft", "wonderland", _part_tag(ch_num)]
                if sc.thread:
                    tags.append(sc.thread)

                # Mix block lists and inline YAML lists across scenes, like real Obsidian Properties.
                if (sc.chapter_num + sc.scene_num) % 2 == 0:
                    chars_yaml = "characters:\n" + "\n".join(f'  - "{cl}"' for cl in char_links)
                    tags_yaml = "tags: [" + ", ".join(tags) + "]"
                else:
                    chars_yaml = "characters: [" + ", ".join(yaml_quote(cl) for cl in char_links) + "]"
                    tags_yaml = "tags:\n" + "\n".join(f"  - {t}" for t in tags)

                aliases_yaml = f'aliases: [{yaml_quote(sc.title)}]'
                fm = (
                    "---\n"
                    f"title: {yaml_quote(sc.title)}\n"
                    f"status: {sc.status}\n"
                    f"pov: {yaml_quote(pov_link)}\n"
                    f"{chars_yaml}\n"
                    f"where: {yaml_quote(sc.where)}\n"
                    f"when: {yaml_quote(sc.when)}\n"
                    f"{aliases_yaml}\n"
                    f"{tags_yaml}\n"
                    "---\n\n"
                )
                body = sc.body
                if sc.chapter_num == 1 and sc.scene_num == 1:
                    body = body.replace(
                        "actually *took a watch out of its waistcoat-pocket*",
                        "actually *took a watch out of its waistcoat-pocket*\n\n![[rabbit-watch.png]]\n",
                        1,
                    )
                    body += (
                        "\n> [!warning]- Continuity watch\n"
                        "> Check [[Alice#Personality|Alice]] reaction speed vs later scenes.\n\n"
                        "See also ==the watch detail== %%note: callback in chapter 11%%.\n"
                    )
                elif sc.chapter_num == 10 and sc.scene_num == 1:
                    body += "\n%% Check rhythm of the quadrille verse before export. %%\n"
                write_text(
                    vault / "Novel" / part_dir / f"Chapter {ch_num}" / f"{stem}.md",
                    fm + f"# {sc.title}\n\n" + body,
                )
        git_commit_days_ago(vault, commit_msg, days_ago=days_ago, hour=20)


def build_big_everything_vault(vault: Path, scenes: list[Scene], characters: dict[str, tuple[dict[str, object], str]]) -> None:
    """Vault 4: Non-Git ~1,000-note personal vault with Alice tucked in a subfolder."""
    novel_dir = vault / "Writing" / "Alice Novel"
    chapters = group_by_chapter(scenes)
    for ch_num in sorted(chapters):
        for sc in chapters[ch_num]:
            stem = f"Scene {sc.scene_num} - {sanitize_filename(sc.title)}"
            chars_yaml = "\n".join(f"  - {c}" for c in sc.characters)
            write_text(
                novel_dir / f"Chapter {ch_num}" / f"{stem}.md",
                "---\n"
                f"title: {yaml_quote(sc.title)}\n"
                f"status: {sc.status}\n"
                f"pov: {sc.pov}\n"
                "characters:\n"
                f"{chars_yaml}\n"
                "---\n\n"
                f"# {sc.title}\n\n"
                f"{sc.body}",
            )

    for name, (fm, body) in characters.items():
        write_text(
            novel_dir / "Characters" / f"{name}.md",
            "---\n"
            f"name: {yaml_quote(name)}\n"
            f"role: {yaml_quote(str(fm.get('role', '')))}\n"
            "---\n\n"
            f"# {name}\n\n"
            f"{body}\n",
        )

    # 365 Daily Notes (2026-01-01 .. 2026-12-31)
    start_day = dt.date(2026, 1, 1)
    for offset in range(365):
        day = start_day + dt.timedelta(days=offset)
        prev_day = day - dt.timedelta(days=1)
        note_num = (offset % 500) + 1
        tasks = ""
        if offset % 2 == 0:
            tasks = (
                "\n## Tasks\n\n"
                f"- [ ] Errand item {offset + 1}\n"
                f"- [ ] Reply to message #{(offset % 17) + 1}\n"
            )
        write_text(
            vault / "Daily Notes" / f"{day.isoformat()}.md",
            "---\n"
            f"date: {day.isoformat()}\n"
            "tags: [daily]\n"
            "---\n\n"
            f"# {day.isoformat()}\n\n"
            f"Previous: [[{prev_day.isoformat()}]] · Reference: [[Note {note_num:03d}]]\n"
            f"{tasks}\n"
            "Quick log entry from a typical day outside the novel draft.\n",
        )

    # 500 Zettelkasten notes
    for i in range(1, 501):
        link_a = ((i * 7) % 500) + 1
        link_b = ((i * 13) % 500) + 1
        topic = ("craft", "history", "systems", "psychology", "design")[i % 5]
        write_text(
            vault / "Zettelkasten" / f"Note {i:03d}.md",
            "---\n"
            f"id: zk-{i:03d}\n"
            f"tags: [zettel, {topic}]\n"
            "---\n\n"
            f"# Note {i:03d}\n\n"
            f"Brief permanent note on {topic}. Connects to [[Note {link_a:03d}]] and "
            f"[[Note {link_b:03d}]].\n",
        )

    # 100 Projects notes
    for i in range(1, 101):
        write_text(
            vault / "Projects" / f"Project {i:03d}.md",
            "---\n"
            f"status: {'active' if i % 4 == 0 else 'archived'}\n"
            "tags: [project]\n"
            "---\n\n"
            f"# Project {i:03d}\n\n"
            f"Tracking notes and links: [[Note {((i * 3) % 500) + 1:03d}]].\n\n"
            f"- [ ] Follow up on milestone for Project {i:03d}\n",
        )

    # 50 Reading notes
    for i in range(1, 51):
        write_text(
            vault / "Reading" / f"Book Note {i:02d}.md",
            "---\n"
            "type: reading-note\n"
            "tags: [reading]\n"
            "---\n\n"
            f"# Book Note {i:02d}\n\n"
            f"Highlights and thoughts connected to [[Note {((i * 9) % 500) + 1:03d}]].\n",
        )

    # 5 Templates with Obsidian/Templater placeholders
    templates = {
        "Daily Note.md": "---\ndate: {{date}}\n---\n\n# {{title}}\n\n- [ ] Top priority\n",
        "Meeting.md": "# <% tp.file.title %>\n\nDate: <% tp.date.now('YYYY-MM-DD') %>\n\n## Notes\n",
        "Zettel.md": "---\ntags: [zettel]\n---\n\n# {{title}}\n\nLinks: [[]]\n",
        "Scene Stub.md": "---\ntitle: {{title}}\npov: [[Alice]]\nstatus: outline\n---\n\n# <% tp.file.title %>\n",
        "Book Review.md": "# {{title}}\n\nAuthor: \nRating: \n\n## Takeaways\n",
    }
    for fname, content in templates.items():
        write_text(vault / "Templates" / fname, content)

    # JSON Canvas
    canvas = {
        "nodes": [
            {
                "id": "node-1",
                "type": "file",
                "file": "Writing/Alice Novel/Chapter 1/Scene 1 - Down the Rabbit-Hole.md",
                "x": 0,
                "y": 0,
                "width": 320,
                "height": 180,
            },
            {
                "id": "node-2",
                "type": "text",
                "text": "Act II pivot: Mad Tea-Party",
                "x": 420,
                "y": 0,
                "width": 260,
                "height": 120,
            },
        ],
        "edges": [
            {"id": "edge-1", "fromNode": "node-1", "fromSide": "right", "toNode": "node-2", "toSide": "left"}
        ],
    }
    write_text(vault / "Canvas" / "Story Map.canvas", json.dumps(canvas, indent=2) + "\n")

    # Obsidian Bases YAML
    base_yaml = (
        "filters:\n"
        "  and:\n"
        '    - file.inFolder("Writing/Alice Novel")\n'
        '    - file.ext == "md"\n'
        "views:\n"
        "  - type: table\n"
        "    name: Scenes\n"
        "    order:\n"
        "      - file.name\n"
        "      - status\n"
        "      - pov\n"
    )
    write_text(vault / "Bases" / "Scenes.base", base_yaml)

    attach = vault / "Attachments" / "map.png"
    attach.parent.mkdir(parents=True, exist_ok=True)
    attach.write_bytes(make_png_bytes(100, 64, bg=(54, 72, 58)))

    write_obsidian_config(
        vault,
        active_file="Writing/Alice Novel/Chapter 1/Scene 1 - Down the Rabbit-Hole.md",
    )


def write_root_readme(out_root: Path) -> None:
    content = (
        "# Proseview Obsidian Test Vaults\n\n"
        "Generated from Proseview's public-domain *Alice's Adventures in Wonderland*\n"
        "demo manuscript by `scripts/make_obsidian_test_vaults.py`.\n\n"
        "| Vault | Git | Book path | What it stress-tests |\n"
        "| :--- | :--- | :--- | :--- |\n"
        "| `01-longform-vault` | No | `Alice in Wonderland/` | Longform v2 `Index.md` ordering & nesting, unnumbered flat scenes, `ignoredFiles`, aliases, wikilinks, embeds, `%%comments%%`, callouts, tasks |\n"
        "| `02-flat-chapters-vault` | Yes (4 commits) | `Book/` | One file per chapter, zero frontmatter, unpadded `Chapter 1`..`Chapter 12` sorting, Git history/streaks |\n"
        "| `03-nested-parts-vault` | Yes (3 commits) | `Novel/` | 3-level `Part / Chapter / Scene` folders, unpadded `Chapter 10`..`12`, Obsidian Properties with `\"[[Wikilinks]]\"` and inline YAML lists |\n"
        "| `04-big-everything-vault` | No | `Writing/Alice Novel/` | Novel nested inside ~1,000 unrelated notes (Daily Notes, Zettelkasten, Projects, Reading, Templates, `.canvas`, `.base`), non-Git |\n\n"
        "## Open in Proseview\n\n"
        "```bash\n"
        f"proseview {out_root / '01-longform-vault'}\n"
        f"proseview {out_root / '02-flat-chapters-vault'}\n"
        f"proseview {out_root / '03-nested-parts-vault'}\n"
        f"proseview {out_root / '04-big-everything-vault'}\n"
        "```\n\n"
        "## Reset / regenerate\n\n"
        "```bash\n"
        "python3 /Users/ari/github/proseview/scripts/make_obsidian_test_vaults.py --force\n"
        "```\n"
    )
    write_text(out_root / "README.md", content)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"Destination directory (default: {DEFAULT_OUT})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Remove and recreate existing vault subdirectories.",
    )
    parser.add_argument(
        "--only",
        nargs="+",
        choices=VAULT_NAMES,
        help="Only regenerate the specified vault(s).",
    )
    args = parser.parse_args()

    out_root = args.out.expanduser().resolve()
    targets = list(args.only) if args.only else list(VAULT_NAMES)

    for name in targets:
        dest = out_root / name
        if dest.exists():
            if not args.force:
                raise SystemExit(
                    f"Refusing to overwrite existing vault: {dest}\n"
                    "Re-run with --force to remove and recreate it."
                )
            shutil.rmtree(dest)

    scenes = load_scenes()
    characters = load_characters()
    out_root.mkdir(parents=True, exist_ok=True)

    builders = {
        "01-longform-vault": lambda p: build_longform_vault(p, scenes, characters),
        "02-flat-chapters-vault": lambda p: build_flat_chapters_vault(p, scenes),
        "03-nested-parts-vault": lambda p: build_nested_parts_vault(p, scenes, characters),
        "04-big-everything-vault": lambda p: build_big_everything_vault(p, scenes, characters),
    }
    for name in targets:
        builders[name](out_root / name)
        print(f"Created {out_root / name}")

    write_root_readme(out_root)
    print(f"Wrote {out_root / 'README.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
