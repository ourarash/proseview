"""Tests for unified comments: plain-comment round-trip, %% TODO/NOTE scanning, and /add-comment."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from proseview.obsidian import iter_percent_comment_blocks, parse_comment_prefix
from proseview.reentry import extract_last_breadcrumb
from proseview.scenes import scan_notes, scan_todos
from proseview.server import _remove_todo_comment, add_comment

REPO_ROOT = Path(__file__).resolve().parents[1]
PROSE_CORE_JS = REPO_ROOT / "proseview" / "templates" / "assets" / "js" / "39-prose-core.js"


def _run_comment_js(cases: list[dict[str, object]]) -> list[dict[str, object]]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    script = (
        "const fs = require('node:fs');\n"
        "globalThis.window = {};\n"
        f"eval(fs.readFileSync({json.dumps(str(PROSE_CORE_JS))}, 'utf8'));\n"
        "const cases = JSON.parse(fs.readFileSync(0, 'utf8'));\n"
        "const out = cases.map(c => {\n"
        "  const parsed = window.parseCommentRaw(c.raw);\n"
        "  const rebuilt = c.build ? window.buildCommentRaw(Object.assign({}, parsed, c.build)) : window.buildCommentRaw(parsed);\n"
        "  return { parsed, rebuilt, label: window.commentPillLabel(parsed.kind, parsed.tag) };\n"
        "});\n"
        "process.stdout.write(JSON.stringify(out));\n"
    )
    proc = subprocess.run(
        [node, "-e", script],
        input=json.dumps(cases),
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def test_parse_and_build_comment_raw_preserves_plain_and_wrappers():
    cases = [
        {"raw": "<!-- maybe cut this beat -->"},
        {"raw": "<!-- TODO: fix pacing -->"},
        {"raw": "<!-- NOTE: watch tone -->"},
        {"raw": "<!-- NOTE[continuity]: second key -->"},
        {"raw": "<!-- BOOKMARK: Act break -->"},
        {"raw": "%% TODO: check date %%"},
        {"raw": "%% NOTE[theme]: mirror motif %%"},
        {"raw": "%% plain obsidian comment %%"},
        {"raw": "%%\nTODO: expand beat\n%%"},
        {"raw": '<img src="assets/map.png" alt="Map">'},
        {"raw": "%% TODO: check date %%", "build": {"kind": "comment"}},
        {"raw": "<!-- maybe cut this -->", "build": {"kind": "todo"}},
    ]
    results = _run_comment_js(cases)

    assert results[0]["parsed"]["kind"] == "comment"
    assert results[0]["label"] == "Comment"
    assert results[0]["rebuilt"] == "<!-- maybe cut this beat -->"

    assert results[1]["parsed"]["kind"] == "todo"
    assert results[1]["label"] == "TODO"
    assert results[1]["rebuilt"] == "<!-- TODO: fix pacing -->"

    assert results[2]["parsed"]["kind"] == "note"
    assert results[2]["label"] == "Note"
    assert results[2]["rebuilt"] == "<!-- NOTE: watch tone -->"

    assert results[3]["parsed"]["kind"] == "note"
    assert results[3]["parsed"]["tag"] == "continuity"
    assert results[3]["label"] == "Continuity"
    assert results[3]["rebuilt"] == "<!-- NOTE[continuity]: second key -->"

    assert results[4]["parsed"]["kind"] == "bookmark"
    assert results[4]["rebuilt"] == "<!-- BOOKMARK: Act break -->"

    assert results[5]["parsed"]["kind"] == "todo"
    assert results[5]["parsed"]["wrapper"] == "%%"
    assert results[5]["rebuilt"] == "%% TODO: check date %%"

    assert results[6]["parsed"]["kind"] == "note"
    assert results[6]["parsed"]["tag"] == "theme"
    assert results[6]["parsed"]["wrapper"] == "%%"
    assert results[6]["rebuilt"] == "%% NOTE[theme]: mirror motif %%"

    assert results[7]["parsed"]["kind"] == "comment"
    assert results[7]["parsed"]["wrapper"] == "%%"
    assert results[7]["rebuilt"] == "%% plain obsidian comment %%"

    assert results[8]["parsed"]["kind"] == "todo"
    assert results[8]["parsed"]["wrapper"] == "%%"
    assert results[8]["parsed"]["multiline"] is True
    assert results[8]["rebuilt"] == "%%\nTODO: expand beat\n%%"

    assert results[9]["parsed"]["kind"] == "html"
    assert results[9]["rebuilt"] == '<img src="assets/map.png" alt="Map">'

    # Toggling preserves original wrapper.
    assert results[10]["rebuilt"] == "%% check date %%"
    assert results[11]["rebuilt"] == "<!-- TODO: maybe cut this -->"


def test_obsidian_percent_todo_and_note_scanning_excludes_plain_and_inline():
    text = (
        "Opening line with %% TODO: inline ignored %% mid-sentence.\n\n"
        "<!-- plain html comment ignored -->\n\n"
        "%% plain obsidian comment ignored %%\n\n"
        "%% TODO: check the train timetable %%\n\n"
        "%%\n"
        "TODO: expand the dock scene\n"
        "%%\n\n"
        "%% NOTE[continuity]: coat is blue here %%\n\n"
        "<!-- TODO: html todo kept -->\n\n"
        "```\n"
        "%% TODO: inside code fence ignored %%\n"
        "```\n"
    )
    blocks = list(iter_percent_comment_blocks(text))
    assert [parse_comment_prefix(inner)[0] for _, _, inner in blocks] == [
        "comment",
        "todo",
        "todo",
        "note",
    ]

    todos = scan_todos({}, text, txt_line_offset=2)
    assert [t["text"] for t in todos] == [
        "check the train timetable",
        "expand the dock scene",
        "html todo kept",
    ]
    assert [t["line"] for t in todos] == [9, 11, 17]

    notes = scan_notes({}, text, txt_line_offset=2)
    assert [(n["tag"], n["text"], n["line"]) for n in notes] == [
        ("continuity", "coat is blue here", 15),
    ]

    scene = SimpleNamespace(text=text, todos=todos)
    crumb = extract_last_breadcrumb(scene)
    assert crumb is not None
    assert crumb[0] == "TODO"
    assert crumb[1] == "html todo kept"


def test_reentry_breadcrumb_reads_percent_note():
    text = "First paragraph.\n\n%% NOTE: remember the torn receipt %%\n"
    scene = SimpleNamespace(text=text, todos=[])
    crumb = extract_last_breadcrumb(scene)
    assert crumb is not None
    assert crumb[0] == "NOTE"
    assert crumb[1] == "remember the torn receipt"


def test_add_comment_writes_html_variants(tmp_path: Path):
    scene = tmp_path / "01-scene.md"
    scene.write_text("First paragraph.\n\nSecond paragraph.\n", encoding="utf-8")

    add_comment(str(scene), "First paragraph", 0, "Fix verb", is_todo=True)
    add_comment(str(scene), "Second paragraph", 0, "Matches ch02", is_todo=False, tag="continuity")
    add_comment(str(scene), "Second paragraph", 0, "Maybe cut this", is_todo=False, tag="")

    saved = scene.read_text(encoding="utf-8")
    assert "<!-- TODO: Fix verb -->" in saved
    assert "<!-- NOTE[continuity]: Matches ch02 -->" in saved
    assert "<!-- Maybe cut this -->" in saved


def test_remove_todo_comment_handles_percent_blocks(tmp_path: Path):
    scene = tmp_path / "01-scene.md"
    raw = (
        "Intro.\n\n"
        "%% TODO: verify harbor tide %%\n\n"
        "%%\n"
        "TODO: rewrite ending beat\n"
        "%%\n\n"
        "Outro.\n"
    )
    scene.write_text(raw, encoding="utf-8")

    _remove_todo_comment(scene, raw, "verify harbor tide", 3)
    after_first = scene.read_text(encoding="utf-8")
    assert "verify harbor tide" not in after_first
    assert "rewrite ending beat" in after_first

    _remove_todo_comment(scene, after_first, "rewrite ending beat", 4)
    after_second = scene.read_text(encoding="utf-8")
    assert "rewrite ending beat" not in after_second
    assert "Intro." in after_second and "Outro." in after_second


def test_comment_syntax_config_and_obsidian_add_comment(tmp_path: Path):
    from proseview.config import Config, ConfigError, _coerce_comment_syntax

    assert Config().comment_syntax == "html"
    assert _coerce_comment_syntax("obsidian") == "obsidian"
    with pytest.raises(ConfigError):
        _coerce_comment_syntax("slash")

    cfg = Config(comment_syntax="obsidian")
    cfg.save(tmp_path)
    reloaded = Config.load(tmp_path)
    assert reloaded.comment_syntax == "obsidian"

    scene = tmp_path / "01-scene.md"
    scene.write_text("First paragraph.\n\nSecond paragraph.\n", encoding="utf-8")
    add_comment(str(scene), "First paragraph", 0, "Check ferry", is_todo=True, syntax="obsidian")
    add_comment(str(scene), "Second paragraph", 0, "Private note", is_todo=False, syntax="obsidian")
    saved = scene.read_text(encoding="utf-8")
    assert "%% TODO: Check ferry %%" in saved
    assert "%% Private note %%" in saved


def test_comment_file_preview_and_incremental_hint():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    script = (
        "const fs = require('node:fs');\n"
        "globalThis.window = { commentSyntax: 'obsidian' };\n"
        f"eval(fs.readFileSync({json.dumps(str(PROSE_CORE_JS))}, 'utf8'));\n"
        "const out = {\n"
        "  commentHint: window.commentModeHint(false, ''),\n"
        "  todoHint: window.commentModeHint(true, ''),\n"
        "  legacyHint: window.commentModeHint(false, 'continuity'),\n"
        "  obsComment: window.commentFilePreview({ text: 'Trim beat', isTodo: false }),\n"
        "  obsTodo: window.commentFilePreview({ text: 'Fix line', isTodo: true, quote: 'He paused' }),\n"
        "};\n"
        "process.stdout.write(JSON.stringify(out));\n"
    )
    proc = subprocess.run([node, "-e", script], text=True, encoding="utf-8", capture_output=True, check=False)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)
    assert "Never prints in exports" in out["commentHint"]
    assert out["todoHint"].startswith("Like a comment,")
    assert "Continuity" in out["legacyHint"]
    assert out["obsComment"] == "%% Trim beat %%"
    assert out["obsTodo"] == '%% TODO: Fix line | "He paused" %%'
