"""Skills on disk for agents whose transport has no skills/list of its own.

Codex answers ``skills/list`` itself. Claude and Agy do not, so Proseview reads
their skill folders here, together with the shared Codex/agents folders, so a
writer's personal skills appear in every agent's ``$`` picker. A chosen skill
reaches those agents as its SKILL.md text in the turn's prompt.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from .scenes import split_frontmatter

SKILL_PROMPT_MAX = 20_000
_DESCRIPTION_MAX = 1000


def _shared_dirs(cwd: Path, home: Path) -> list[tuple[Path, str]]:
    return [
        (cwd / ".agents" / "skills", "Project"),
        (home / ".agents" / "skills", "Personal"),
        (home / ".codex" / "skills", "Codex"),
    ]


def claude_skill_dirs(cwd: str | Path, home: Path | None = None) -> list[tuple[Path, str]]:
    cwd, home = Path(cwd), home or Path.home()
    return [
        (cwd / ".claude" / "skills", "Project"),
        (home / ".claude" / "skills", "Claude"),
        *_shared_dirs(cwd, home),
    ]


def agy_skill_dirs(cwd: str | Path, home: Path | None = None) -> list[tuple[Path, str]]:
    cwd, home = Path(cwd), home or Path.home()
    return [
        (cwd / ".agent" / "skills", "Project"),
        (home / ".gemini" / "config" / "skills", "Antigravity"),
        (home / ".gemini" / "antigravity" / "skills", "Antigravity"),
        *_shared_dirs(cwd, home),
    ]


def _frontmatter_text(frontmatter: dict[str, object], key: str) -> str:
    value = frontmatter.get(key)
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


def scan_skills(dirs: Iterable[tuple[Path, str]]) -> list[dict[str, Any]]:
    """Enabled skills in *dirs*, first folder winning when two share a name."""
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for root, scope in dirs:
        try:
            children = sorted(root.iterdir())
        except OSError:
            continue
        for child in children:
            if child.name.startswith("."):
                continue
            skill_md = child / "SKILL.md"
            try:
                raw = skill_md.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            frontmatter, _body = split_frontmatter(raw)
            name = _frontmatter_text(frontmatter, "name") or child.name
            if name in seen:
                continue
            seen.add(name)
            rows.append({
                "name": name,
                "path": str(skill_md),
                "enabled": True,
                "description": _frontmatter_text(frontmatter, "description")[:_DESCRIPTION_MAX],
                "scope": scope,
            })
    return rows


def skills_list_result(cwds: Iterable[str], dirs_for) -> dict[str, Any]:
    """A ``skills/list`` answer shaped like Codex's, one group per cwd."""
    return {"data": [{"cwd": cwd, "skills": scan_skills(dirs_for(cwd))} for cwd in cwds]}


def skill_prompt_text(items: Iterable[Any]) -> str:
    """Prompt text for the ``skill`` input items of a turn."""
    blocks: list[str] = []
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "skill":
            continue
        path = Path(str(item.get("path") or ""))
        if path.name != "SKILL.md":
            continue
        try:
            raw = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        _frontmatter, body = split_frontmatter(raw)
        body = body.strip()[:SKILL_PROMPT_MAX]
        if not body:
            continue
        name = str(item.get("name") or path.parent.name)
        blocks.append(
            f"Use the {name} skill for this turn. Its instructions follow. "
            f"Files they mention are relative to {path.parent}.\n\n"
            f"BEGIN SKILL ({name})\n{body}\nEND SKILL"
        )
    return "\n\n".join(blocks)
