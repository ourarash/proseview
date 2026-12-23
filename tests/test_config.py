"""Tests for the ``.proseview.yaml`` loader and defaults.

M1 contract: every book-specific constant lives in the config; a missing
``.proseview.yaml`` yields defaults without warning; unknown keys warn but
still load; invalid values fail loudly.
"""

from __future__ import annotations

import sys
import warnings
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from proseview.config import (  # noqa: E402
    Config,
    ConfigError,
    DiscussConfig,
    EditorConfig,
    RepoTabConfig,
    _parse_yaml,
)


def test_defaults_when_file_missing(tmp_path: Path):
    cfg = Config.load(tmp_path)
    assert cfg == Config()
    assert cfg.manuscript_path == "manuscript/"
    assert cfg.target_words == 80000
    assert cfg.mattr_band == (0.66, 0.72)
    assert cfg.editor.scheme == "vscode"
    assert cfg.source_line_numbers is True
    assert cfg.source_line_number_style == "range"
    assert cfg.source_line_breaks is False


def test_roundtrip_full_config(tmp_path: Path):
    import textwrap

    (tmp_path / ".proseview.yaml").write_text(
        textwrap.dedent(
            """\
            manuscript_path: book/
            target_words: 90000
            daily_target: 750
            mattr_band: [0.70, 0.80]
            mtld_band: [100, 140]
            chapter_pattern: "part*"
            characters:
              - Alpha
              - Bravo
            locations:
              - Riverfront
            editor:
              scheme: cursor
            """
        ),
        encoding="utf-8",
    )
    cfg = Config.load(tmp_path)
    assert cfg.manuscript_path == "book/"
    assert cfg.target_words == 90000
    assert cfg.daily_target == 750
    assert cfg.mattr_band == (0.70, 0.80)
    assert cfg.mtld_band == (100.0, 140.0)
    assert cfg.chapter_pattern == "part*"
    assert cfg.characters == ("Alpha", "Bravo")
    assert cfg.locations == ("Riverfront",)
    assert cfg.editor == EditorConfig(scheme="cursor", url_template=None)


def test_manuscript_path_is_normalized_with_trailing_slash(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        "manuscript_path: book\n", encoding="utf-8",
    )
    cfg = Config.load(tmp_path)
    assert cfg.manuscript_path == "book/"
    assert cfg.manuscript_subdir == "book"


def test_custom_editor_requires_url_template(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        "editor:\n  scheme: custom\n", encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="url_template"):
        Config.load(tmp_path)


def test_custom_editor_accepts_url_template(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        'editor:\n  scheme: custom\n  url_template: "emacsclient:{abs_path}#L{line}"\n',
        encoding="utf-8",
    )
    cfg = Config.load(tmp_path)
    assert cfg.editor.scheme == "custom"
    assert cfg.editor.url_template == "emacsclient:{abs_path}#L{line}"


@pytest.mark.parametrize("scheme", ["javascript", "data", "vbscript", " JAVASCRIPT"])
def test_custom_editor_rejects_browser_executable_url_schemes(tmp_path: Path, scheme: str):
    (tmp_path / ".proseview.yaml").write_text(
        f'editor:\n  scheme: custom\n  url_template: "{scheme}:{{abs_path}}"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="browser-executable"):
        Config.load(tmp_path)


@pytest.mark.parametrize("scheme", [r"java\tscript", r"java\nscript", r"java\rscript"])
def test_custom_editor_rejects_controls_inside_url_schemes(tmp_path: Path, scheme: str):
    (tmp_path / ".proseview.yaml").write_text(
        f'editor:\n  scheme: custom\n  url_template: "{scheme}:{{abs_path}}"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="controls"):
        Config.load(tmp_path)


def test_unknown_editor_scheme_rejected(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        "editor:\n  scheme: nano\n", encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="nano"):
        Config.load(tmp_path)


def test_unknown_top_level_key_warns_but_loads(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        "target_words: 65000\nmystery_key: 42\n", encoding="utf-8",
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        cfg = Config.load(tmp_path)
    assert cfg.target_words == 65000
    assert any("mystery_key" in str(w.message) for w in caught)


def test_invalid_band_raises(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        "mattr_band: [0.74]\n", encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="mattr_band"):
        Config.load(tmp_path)


def test_invalid_target_words_raises(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        "target_words: many\n", encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="target_words"):
        Config.load(tmp_path)


def test_repo_tab_defaults_are_populated():
    cfg = Config()
    assert cfg.repo_tab == RepoTabConfig()
    assert "plans" in cfg.repo_tab.folders
    assert "manuscript" not in cfg.repo_tab.folders
    assert cfg.repo_tab.preview_max_bytes == 512 * 1024


def test_repo_tab_config_loaded(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        "repo_tab:\n"
        "  folders:\n"
        "    - craft\n"
        "    - process\n"
        "  preview_max_bytes: 2048\n",
        encoding="utf-8",
    )
    cfg = Config.load(tmp_path)
    assert cfg.repo_tab.folders == ("craft", "process")
    assert cfg.repo_tab.preview_max_bytes == 2048


def test_repo_tab_preview_max_bytes_must_be_positive(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        "repo_tab:\n  preview_max_bytes: 0\n", encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="preview_max_bytes"):
        Config.load(tmp_path)


def test_discuss_selection_presets_are_trimmed_and_deduplicated(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text(
        "discuss:\n"
        "  selection_presets:\n"
        "    - Is the grammar correct?\n"
        "    - '  Make this more direct.  '\n"
        "    - Is the grammar correct?\n",
        encoding="utf-8",
    )

    cfg = Config.load(tmp_path)

    assert cfg.discuss == DiscussConfig(
        selection_presets=("Is the grammar correct?", "Make this more direct.")
    )


@pytest.mark.parametrize(
    "value",
    ["one prompt", ["valid", ""], ["valid", 42]],
)
def test_discuss_selection_presets_reject_invalid_values(tmp_path: Path, value: object):
    import yaml

    (tmp_path / ".proseview.yaml").write_text(
        yaml.safe_dump({"discuss": {"selection_presets": value}}),
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="discuss.selection_presets"):
        Config.load(tmp_path)


def test_config_save_preserves_discuss_selection_presets(tmp_path: Path):
    cfg = Config().with_overrides(
        discuss=DiscussConfig(selection_presets=("Check the point of view.",))
    )

    cfg.save(tmp_path)

    assert Config.load(tmp_path).discuss == cfg.discuss


def test_yaml_parser_handles_comments_and_blanks():
    parsed = _parse_yaml(
        """
# top-level comment
target_words: 42
mattr_band: [0.70, 0.80]

characters:
  # nested comment
  - Nima
  - Mira
"""
    )
    assert parsed["target_words"] == 42
    assert parsed["mattr_band"] == [0.70, 0.80]
    assert parsed["characters"] == ["Nima", "Mira"]

def test_config_save_preserves_comments(tmp_path: Path):
    import textwrap
    yaml_path = tmp_path / ".proseview.yaml"
    yaml_path.write_text(
        textwrap.dedent(
            """\
            # This is my target
            target_words: 80000
            
            # The band
            mattr_band:
              - 0.74
              - 0.77
            """
        ),
        encoding="utf-8"
    )
    
    cfg = Config.load(tmp_path)
    new_cfg = cfg.with_overrides(target_words=90000, mattr_band=(0.80, 0.90))
    new_cfg.save(tmp_path)
    
    result = yaml_path.read_text(encoding="utf-8")
    assert "# This is my target" in result
    assert "target_words: 90000" in result
    assert "# The band" in result
    assert "- 0.8" in result
    assert "- 0.9" in result

def test_config_save_creates_new_file(tmp_path: Path):
    yaml_path = tmp_path / ".proseview.yaml"
    assert not yaml_path.exists()
    
    cfg = Config()
    new_cfg = cfg.with_overrides(target_words=95000)
    new_cfg.save(tmp_path)
    
    assert yaml_path.exists()
    result = yaml_path.read_text(encoding="utf-8")
    assert "target_words: 95000" in result


def test_callout_colours_load_and_survive_a_save(tmp_path: Path):
    text = (
        "# my colours\n"
        "callouts:\n"
        "  letter:\n"
        "    background: \"#f7f1e6\"\n"
        "  sms:\n"
        "    background:\n"
        "      graphite-dark: \"#232c33\"  # cool\n"
    )
    (tmp_path / ".proseview.yaml").write_text(text)
    cfg = Config.load(tmp_path)
    assert dict(cfg.callouts) == {
        "letter": (("default", "#f7f1e6"), ("print", "#f7f1e6")),
        "sms": (("graphite-dark", "#232c33"),),
    }
    cfg.with_overrides(target_words=1000).save(tmp_path)
    saved = (tmp_path / ".proseview.yaml").read_text()
    assert "graphite-dark: \"#232c33\"  # cool" in saved
    assert Config.load(tmp_path).callouts == cfg.callouts


def test_a_bad_callout_colour_fails_loudly(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text("callouts:\n  sms:\n    background: blue\n")
    with pytest.raises(ConfigError, match=r"callouts\.sms\.background: 'blue' is not a hex colour"):
        Config.load(tmp_path)


def test_a_band_from_settings_is_two_numbers_low_first_within_limits():
    from proseview.config import validated_band

    assert validated_band("mtld_band", [70, 90]) == (70.0, 90.0)
    assert validated_band("mattr_band", [0.7, 0.8]) == (0.7, 0.8)
    for bad in ([90, 70], [80, 80], [0.5, 1.5], [0, 10], "70-90", [70]):
        key = "mattr_band" if bad == [0.5, 1.5] else "mtld_band"
        with pytest.raises(ConfigError):
            validated_band(key, bad)


def test_a_book_still_carrying_the_old_mattr_default_gets_the_new_one(tmp_path: Path):
    """`proseview init` used to write 0.74-0.77, which flagged nearly every scene."""
    (tmp_path / ".proseview.yaml").write_text("mattr_band: [0.74, 0.77]\n")
    assert Config.load(tmp_path).mattr_band == Config().mattr_band
    (tmp_path / ".proseview.yaml").write_text("mattr_band: [0.70, 0.75]\n")
    assert Config.load(tmp_path).mattr_band == (0.70, 0.75)


def test_lexical_bands_say_where_each_range_comes_from(tmp_path: Path):
    from proseview.config import lexical_bands

    (tmp_path / ".proseview.yaml").write_text("genre: literary\n")
    bands = lexical_bands(Config.load(tmp_path), tmp_path)
    assert {k: bands[k] for k in ("mattr", "mtld", "mattrSource", "mtldSource", "genre", "preset")} == {
        "mattr": [0.66, 0.72], "mtld": [85.0, 110.0], "mattrSource": "default",
        "mtldSource": "genre", "genre": "Historical & literary", "preset": "literary"}
    assert bands["label"] == "Literary"
    assert [p["label"] for p in bands["presets"]] == ["Children's", "Contemporary", "Literary", "Fantasy / sci-fi"]
    (tmp_path / ".proseview.yaml").write_text("genre: literary\nmtld_band: [70, 90]\n")
    bands = lexical_bands(Config.load(tmp_path), tmp_path)
    assert bands["mtld"] == [70, 90] and bands["mtldSource"] == "book" and bands["preset"] == "custom"
    assert bands["label"] == "your custom range"
    # A genre's own ranges, set in the book, are that genre's preset.
    (tmp_path / ".proseview.yaml").write_text("genre: literary\nmtld_band: [90, 120]\n")
    assert lexical_bands(Config.load(tmp_path), tmp_path)["preset"] == "speculative"


def test_save_can_unset_a_band_so_it_follows_its_default_again(tmp_path: Path):
    (tmp_path / ".proseview.yaml").write_text("genre: literary\n# mine\nmtld_band: [70, 90]\n")
    cfg = Config.load(tmp_path)
    cfg.save(tmp_path, unset=["mtld_band"])
    text = (tmp_path / ".proseview.yaml").read_text()
    assert "mtld_band" not in text and "genre: literary" in text
    assert Config.load(tmp_path).mtld_band == (85.0, 110.0)


def test_add_repo_tab_folder(tmp_path: Path):
    from proseview.config import add_repo_tab_folder

    # Adding when no file exists creates .proseview.yaml with defaults + folder
    folders = add_repo_tab_folder(tmp_path, "source")
    assert "source" in folders
    assert "plans" in folders
    cfg = Config.load(tmp_path)
    assert "source" in cfg.repo_tab.folders

    # Adding another folder preserves existing folders
    folders2 = add_repo_tab_folder(tmp_path, "scripts")
    assert "scripts" in folders2
    assert "source" in folders2
    cfg2 = Config.load(tmp_path)
    assert "scripts" in cfg2.repo_tab.folders
    assert "source" in cfg2.repo_tab.folders

    # Adding an already present folder is a no-op
    folders3 = add_repo_tab_folder(tmp_path, "source")
    assert folders3.count("source") == 1

    # Invalid names raise ValueError
    with pytest.raises(ValueError):
        add_repo_tab_folder(tmp_path, "")
    with pytest.raises(ValueError):
        add_repo_tab_folder(tmp_path, "../outside")
    with pytest.raises(ValueError):
        add_repo_tab_folder(tmp_path, ".hidden")



def test_source_display_preferences_roundtrip_and_preserve_book_settings(tmp_path):
    path = tmp_path / '.proseview.yaml'
    path.write_text('# My book\ntarget_words: 90000\n')
    cfg = Config.load(tmp_path).with_overrides(source_line_numbers=False, source_line_number_style='first', source_line_breaks=True, wrap_width=72)
    cfg.save(tmp_path)
    assert Config.load(tmp_path) == cfg
    assert '# My book' in path.read_text()
    assert 'target_words: 90000' in path.read_text()
    cfg.with_overrides(source_line_numbers=True, source_line_number_style='range', source_line_breaks=False).save(tmp_path)
    loaded = Config.load(tmp_path)
    assert loaded.source_line_numbers is True
    assert loaded.source_line_number_style == 'range'
    assert loaded.source_line_breaks is False
    assert loaded.wrap_width == 72


@pytest.mark.parametrize('key,value', [('source_line_numbers','yes'), ('source_line_breaks',1), ('source_line_breaks',None), ('source_line_number_style','both'), ('source_line_number_style',False)])
def test_invalid_source_display_preferences_are_rejected(key,value):
    with pytest.raises(ConfigError,match=key):
        Config._from_raw({key:value})
