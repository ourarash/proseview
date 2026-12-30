"""Small fixes from the 24 Dec UI/UX audit."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from proseview.config import Config, ExportConfig
from proseview.generator import build_dashboard
from proseview.lexical import top_repeated_content_words

DEMO = Path(__file__).resolve().parents[1] / "fixtures" / "demo-book"


def test_the_tab_names_the_book_not_a_generic_dashboard(tmp_path):
    root = tmp_path / "the-glass-harbor"
    shutil.copytree(DEMO, root)
    cfg = Config.load(root)
    html = build_dashboard(root, cfg.with_overrides(export=ExportConfig()))
    title = re.search(r"<title>(.*?)</title>", html).group(1)
    assert title == "The Glass Harbor · Proseview"
    html = build_dashboard(root, cfg.with_overrides(export=ExportConfig(title="Alice's Adventures in Wonderland")))
    title = re.search(r"<title>(.*?)</title>", html).group(1)
    assert title == "Alice&#39;s Adventures in Wonderland · Proseview"


def test_repeated_words_read_as_word_times_count():
    text = " ".join(["The dance began and the dance went on."] * 6)
    _, examples = top_repeated_content_words(text, set())
    assert "dance\u00a0\u00d712" in examples, examples
