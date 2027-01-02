"""Configuration loader for ``.proseview.yaml``.

Holds the v1 config surface defined in the implementation plan: manuscript
path, target word count and daily cadence, lexical goal bands, chapter glob,
character and location overrides, and editor handoff settings. Every key has
a default so a repo without ``.proseview.yaml`` still produces a dashboard.

The loader implements a narrow subset of YAML sufficient for the v1 config
shape (scalars, inline arrays, block lists, one level of nested mapping).
Adopting PyYAML is an option tracked in the plan's Open Questions; for now
the stdlib-only parser keeps v1 single-file-ish.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .callouts import CalloutColours, parse_colours


DEFAULT_EDITOR_SCHEME = "vscode"
BUILTIN_EDITOR_SCHEMES = {"vscode", "cursor", "zed", "positron", "custom"}

# These defaults are conventions, not hard requirements. A novel repo that
# uses different folder names sets `characters_path`, `skills_path`, and
# `repo_tab.folders` in its `.proseview.yaml`; missing folders are simply
# skipped at render time.
DEFAULT_CHARACTERS_PATH = "story-bible/characters"
DEFAULT_SKILLS_PATH = ".proseview/skills"
DEFAULT_REPO_TAB_FOLDERS: tuple[str, ...] = (
    "plans", "continuity", "outline", "story-bible", "docs", "templates",
)
DEFAULT_REPO_TAB_PREVIEW_MAX_BYTES = 512 * 1024

# Typical MTLD ranges by genre.
#
# MTLD is length-independent by construction: McCarthy & Jarvis (2010), "MTLD,
# vocd-D, and HD-D: A validation study of sophisticated approaches to lexical
# diversity assessment" (Behavior Research Methods), established the 0.72
# factor threshold this project uses in ``lexical.MTLD_THRESHOLD``. That part
# has a citation.
#
# These bands do not. They are the consensus ranges reported across corpus
# stylistics work, not a measurement anyone made here, which is why the UI
# calls them "typical" rather than "benchmarked". They exist because the
# alternative -- one hardcoded pair for every book ever written -- badged most
# of Alice in Wonderland as too repetitive.
#
# The direction is the useful part and it is not controversial: dialogue-heavy
# contemporary prose repeats pronouns and auxiliaries, so it scores lower;
# world-building genres keep introducing distinct nouns, so they score higher.
GENRE_MTLD_BANDS: dict[str, tuple[float, float]] = {
    "childrens": (40.0, 60.0),
    "contemporary": (60.0, 85.0),
    "literary": (85.0, 110.0),
    "speculative": (90.0, 120.0),
}
GENRE_LABELS: dict[str, str] = {
    "childrens": "Children's / middle grade",
    "contemporary": "Commercial & contemporary",
    "literary": "Historical & literary",
    "speculative": "Fantasy & science fiction",
}
DEFAULT_GENRE = "contemporary"
DISCUSS_SELECTION_PRESET_MAX = 12
DISCUSS_SELECTION_PRESET_LENGTH_MAX = 32_768
DISCUSS_PROMPT_MAX = 16_000


@dataclass(frozen=True)
class EditorConfig:
    scheme: str = DEFAULT_EDITOR_SCHEME
    url_template: str | None = None


@dataclass(frozen=True)
class RepoTabConfig:
    folders: tuple[str, ...] = DEFAULT_REPO_TAB_FOLDERS
    preview_max_bytes: int = DEFAULT_REPO_TAB_PREVIEW_MAX_BYTES


@dataclass(frozen=True)
class DiscussConfig:
    """Discuss & craft review behavior and prompt defaults per book."""

    selection_presets: tuple[str, ...] = ()
    #: Which agent tab the dock opens on. Both tabs always exist and run
    #: independently; this only decides which one is in front to begin with.
    agent: str = "codex"
    #: Whether scene passes / craft reviews attach scene YAML frontmatter in notes.
    include_frontmatter: bool = True
    #: Whether scene passes / craft reviews attach +/-1 adjacent scene excerpts.
    include_adjacent_scenes: bool = True
    #: Whether Discuss turns/reviews attach the scene beat map by default.
    include_beatmap: bool = False
    #: Custom override for Discuss DEVELOPER_INSTRUCTIONS; empty uses Proseview's default.
    developer_instructions: str = ""
    #: Per-skill prompt overrides for built-in Discuss/Craft skills, as (action_id, text).
    skill_prompts: tuple[tuple[str, str], ...] = ()

    def skill_prompt(self, key: str) -> str | None:
        return dict(self.skill_prompts).get(key)


# Default and upper bound for each beat map list limit.
BEATMAP_LIMITS = {"max_links": (8, 30), "max_open_setups": (5, 15), "max_threads": (4, 10)}


def beatmap_limit(value: Any, key: str) -> int:
    """A beat map list limit from config or Settings, clamped to its range."""
    default, top = BEATMAP_LIMITS[key]
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(0, min(top, n))


@dataclass(frozen=True)
class BeatMapConfig:
    """The ``beatmap:`` block in .proseview.yaml."""

    agent: str = "claude"
    model: str = ""
    placement: str = "vertical"
    target_beats: str = "auto"
    # "auto" or a range such as "2-4"; see beatmap.MOMENT_COUNT_OPTIONS.
    moments_per_beat: str = "auto"
    # "short", "descriptive" or "sentence"; see beatmap.TITLE_STYLES.
    title_style: str = "short"
    instructions: bool = True
    prompt: str = ""
    tension_rubric: str = ""
    # Most setup/echo links, "left open" items and threads one map lists.
    max_links: int = 8
    max_open_setups: int = 5
    max_threads: int = 4


SCENE_IMAGE_ASPECT_RATIOS: tuple[str, ...] = ("16:9", "3:2", "4:3", "1:1")
SCENE_IMAGE_STYLE_PRESETS: tuple[str, ...] = (
    "ink_watercolor",
    "woodcut",
    "film_still",
    "charcoal",
    "oil_painting",
    "gouache",
    "custom",
)


@dataclass(frozen=True)
class SceneImageConfig:
    """The ``scene_image:`` block in .proseview.yaml."""

    agent: str = "codex"
    model: str = ""
    style_preset: str = "ink_watercolor"
    style: str = ""
    aspect_ratio: str = "16:9"
    assets_dir: str = "assets"
    width: int = 600
    include_frontmatter: bool = True
    include_characters: bool = True
    instructions: bool = True
    prompt: str = ""


#: Agents Discuss can be pointed at.
DISCUSS_AGENTS: tuple[str, ...] = ("codex", "claude", "agy")

#: What a highlight suggestion is shown besides the marked passage.
SUGGESTION_CONTEXTS: tuple[str, ...] = ("paragraph", "scene")
SUGGESTION_PROMPT_MAX = 8000
GROUP_DISPLAY_NAME_MAX = 60


@dataclass(frozen=True)
class SuggestionsConfig:
    """What a highlight's Suggest button tells the agent, per book.

    The model, effort, tools and MCP servers are the writer's, per computer,
    and live with the app's own state; these travel with the book.
    """

    #: Whether the agent reads the project's own instructions (AGENTS.md,
    #: CLAUDE.md) as the chat does.
    instructions: bool = True
    #: The passage's paragraph, or the whole scene, as context.
    context: str = "paragraph"
    #: The shared instruction; empty means Prosview's default.
    prompt: str = ""
    #: Per-check instructions that replace the defaults, as (check, text).
    pass_prompts: tuple[tuple[str, str], ...] = ()

    def pass_prompt(self, key: str) -> str | None:
        return dict(self.pass_prompts).get(key)


@dataclass(frozen=True)
class GroupConfig:
    """The ``group:`` block: book-level names and prompts for the Group."""

    critic1_prompt: str = ""
    critic2_prompt: str = ""
    critic3_prompt: str = ""
    preset_prompts: tuple[tuple[str, str], ...] = ()
    critic1_name: str = "Story Editor"
    critic2_name: str = "Voice Editor"
    critic3_name: str = "Continuity Editor"
    moderator_name: str = "Moderator"
    #: Whether Group turns include scene YAML frontmatter notes.
    include_frontmatter: bool = True
    #: Optional override for shared Group editorial guidance; empty uses Proseview's default.
    instructions: str = ""

    def preset_prompt(self, key: str) -> str | None:
        return dict(self.preset_prompts).get(key)


#: Accepted values for ``images``, loosest first.
IMAGE_MODES: tuple[str, ...] = ("all", "local", "off")


@dataclass(frozen=True)
class ImagesConfig:
    """Whether rendered Markdown may load images, and from where.

    ``all``   -- repo images and remote URLs both load.
    ``local`` -- only files inside this repository, served by this server. A
                 remote URL cannot report back who opened a document.
    ``off``   -- nothing loads; every image shows its alt text.

    ``remote_in_agent_output`` stays separate so it can be explicitly enabled
    without weakening the default local-first boundary. Discuss renders text an
    agent produced, so a remote image there is chosen by the model rather than
    by you: loading it tells that host your IP and that you opened the document.
    """

    mode: str = "all"
    remote_in_agent_output: bool = False


@dataclass(frozen=True)
class StoryConfig:
    """Which frontmatter keys carry the story-layer fields.

    Defaults are the names Proseview documents. A manuscript that already uses
    its own convention points these at its own keys instead of rewriting 48
    files.
    """

    thread_field: str = "thread"
    day_field: str = "day"
    label_field: str = "label"


#: Human-readable color names for ``labels.palette``, matching ``--story-c0``..``--story-c7``.
LABEL_COLORS: tuple[str, ...] = ("blue", "orange", "teal", "amber", "pink", "green", "purple", "red")
#: Legacy alias tokens ``c0``..``c7`` accepted alongside :data:`LABEL_COLORS`.
LABEL_SLOTS: tuple[str, ...] = tuple(f"c{i}" for i in range(8))
#: Mapping from color name or legacy slot token to Story color slot index ``0..7``.
LABEL_COLOR_TO_SLOT: dict[str, int] = {
    **{name: idx for idx, name in enumerate(LABEL_COLORS)},
    **{slot: idx for idx, slot in enumerate(LABEL_SLOTS)},
}


@dataclass(frozen=True)
class LabelsConfig:
    """Optional ``labels:`` block in ``.proseview.yaml``."""

    palette: tuple[tuple[str, str], ...] = ()

    def slot_for(self, label: str) -> str | None:
        return dict(self.palette).get(label)


#: Accepted values for ``export.format``: what the dashboard made last.
EXPORT_FORMATS: tuple[str, ...] = ("epub", "pdf-print", "pdf-share", "docx", "all")

#: Accepted values for ``export.epub_version``.
EXPORT_EPUB_VERSIONS: tuple[str, ...] = ("epub3", "epub2")

#: Accepted values for ``export.selections.<name>.order``.
EXPORT_SELECTION_ORDERS: tuple[str, ...] = ("book", "custom")


@dataclass(frozen=True)
class ExportSelection:
    """A named choice of chapters and scenes to export.

    *picks* are ``("chapter", token)`` or ``("scene", token)`` pairs, kept in
    the order they were given so a ``custom`` order can follow them. Tokens are
    resolved against the manuscript at export time, so scenes added later to a
    picked chapter are included without editing the selection.
    """

    name: str = ""
    picks: tuple[tuple[str, str], ...] = ()
    order: str = "book"


@dataclass(frozen=True)
class ExportConfig:
    """The ``export:`` block: what ``proseview export`` remembers.

    ``identifier`` is written once by the first export and reused, so an
    e-reader recognises a re-export as the same book rather than a new one.
    The book details (title through ``cover_image``) are written by the
    dashboard after each export and read by the CLI as its defaults, so the
    second export is one click and the command line agrees with it.
    ``cover_image`` is a path inside the novel's folder.
    """

    identifier: str = ""
    style: str = ""
    scene_titles: bool | None = None
    selections: tuple[ExportSelection, ...] = ()
    title: str = ""
    subtitle: str = ""
    author: str = ""
    language: str = ""
    epub_version: str = ""
    cover_image: str = ""
    format: str = ""
    trim: str = ""
    paper: str = ""
    font_size: str = ""
    point_size: str = ""
    recto_chapters: bool | None = None
    contact: str = ""
    copyright_page: bool | None = None
    isbn: str = ""
    dedication: str = ""
    also_by: str = ""
    matter_files: bool | None = None

    def selection(self, name: str) -> ExportSelection | None:
        wanted = name.strip().casefold()
        for saved in self.selections:
            if saved.name.casefold() == wanted:
                return saved
        return None


#: The MATTR default before 0.66, which ``proseview init`` wrote into every
#: new book. A book still carrying it gets today's default instead.
_OLD_MATTR_DEFAULT = (0.74, 0.77)


def _current_mattr_band(value: Any) -> Any:
    if isinstance(value, (list, tuple)) and tuple(value) == _OLD_MATTR_DEFAULT:
        return Config.mattr_band
    return value


@dataclass(frozen=True)
class Config:
    manuscript_path: str = "manuscript/"
    characters_path: str = DEFAULT_CHARACTERS_PATH
    skills_path: str = DEFAULT_SKILLS_PATH
    target_words: int = 80000
    daily_target: int = 500
    wrap_width: int = 80
    wrap_on_save: bool = False
    source_line_numbers: bool = True
    source_line_number_style: str = "range"
    source_line_breaks: bool = False
    comment_syntax: str = "html"
    genre: str = DEFAULT_GENRE
    # A floor, read per scene: MATTR over 100-word runs. The old (0.74, 0.77)
    # flagged 38 of the 39 scenes of Alice in Wonderland; 0.66 flags the few
    # that really do repeat words close together, in any genre.
    mattr_band: tuple[float, float] = (0.66, 0.72)
    # Derived from ``genre`` unless the file sets it explicitly. The old default
    # was (105, 130), a pair of numbers with nothing behind them: it badged most
    # of Alice in Wonderland as too repetitive.
    mtld_band: tuple[float, float] = GENRE_MTLD_BANDS["contemporary"]
    chapter_pattern: str = "ch*"
    characters: tuple[str, ...] = ()
    locations: tuple[str, ...] = ()
    editor: EditorConfig = field(default_factory=EditorConfig)
    repo_tab: RepoTabConfig = field(default_factory=RepoTabConfig)
    discuss: DiscussConfig = field(default_factory=DiscussConfig)
    suggestions: SuggestionsConfig = field(default_factory=SuggestionsConfig)
    group: GroupConfig = field(default_factory=GroupConfig)
    images: ImagesConfig = field(default_factory=ImagesConfig)
    story: StoryConfig = field(default_factory=StoryConfig)
    labels: LabelsConfig = field(default_factory=LabelsConfig)
    export: ExportConfig = field(default_factory=ExportConfig)
    max_backups: int = 50
    #: Background colours per callout type (see :mod:`proseview.callouts`).
    callouts: CalloutColours = ()
    beatmap: BeatMapConfig = field(default_factory=BeatMapConfig)
    scene_image: SceneImageConfig = field(default_factory=SceneImageConfig)
    parts: bool = False
    chapter_per_file: bool = False
    natural_sort: bool = False
    exclude_dirs: tuple[str, ...] = ()
    longform_index: str = ""
    longform_title: str = ""
    inferred_characters_path: str | None = None
    book_setup_issue: str = ""
    book_setup_required: bool = False

    @property
    def natural_scene_order(self) -> bool:
        return self.natural_sort or self.parts or self.chapter_per_file

    @property
    def manuscript_subdir(self) -> str:
        return self.manuscript_path.rstrip("/")

    @property
    def characters_dir(self) -> str:
        return self.characters_path.rstrip("/")

    @property
    def skills_dir(self) -> str:
        return self.skills_path.rstrip("/")

    @classmethod
    def load(cls, repo_root: Path, *, resolve_book: bool = True) -> "Config":
        """Load ``.proseview.yaml`` from ``repo_root``, falling back to defaults.

        Missing file: silently returns defaults. Unknown top-level keys: warned
        once but the rest of the config still loads. Invalid values for known
        keys raise ``ConfigError`` so the CLI fails loudly rather than silently
        rendering wrong numbers.
        """
        path = repo_root / ".proseview.yaml"
        raw = _parse_yaml(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
        cfg = cls._from_raw(raw, source=path)
        if resolve_book:
            from .vaults import book_config

            return book_config(repo_root, cfg, raw)
        return cfg

    @classmethod
    def _from_raw(cls, raw: dict[str, Any], *, source: Path | None = None) -> "Config":
        defaults = cls()
        known = set(_config_field_names())
        for key in raw:
            if key not in known:
                import warnings
                origin = f" ({source})" if source else ""
                warnings.warn(f"proseview: unknown config key {key!r}{origin}; ignoring",
                              stacklevel=2)

        manuscript_path = _coerce_str(raw.get("manuscript_path", defaults.manuscript_path),
                                      "manuscript_path")
        if not manuscript_path.endswith("/"):
            manuscript_path = manuscript_path + "/"

        genre = _coerce_genre(raw.get("genre", defaults.genre))

        return cls(
            manuscript_path=manuscript_path,
            characters_path=_coerce_str(raw.get("characters_path", defaults.characters_path),
                                        "characters_path"),
            skills_path=_coerce_str(raw.get("skills_path", defaults.skills_path),
                                    "skills_path"),
            target_words=_coerce_int(raw.get("target_words", defaults.target_words),
                                     "target_words"),
            daily_target=_coerce_int(raw.get("daily_target", defaults.daily_target),
                                     "daily_target"),
            wrap_width=_coerce_wrap_width(raw.get("wrap_width", 80)),
            wrap_on_save=_coerce_wrap_on_save(raw.get("wrap_on_save", False)),
            source_line_numbers=_coerce_source_bool(raw.get("source_line_numbers", True), "source_line_numbers"),
            source_line_number_style=_coerce_source_line_number_style(raw.get("source_line_number_style", "range")),
            source_line_breaks=_coerce_source_bool(raw.get("source_line_breaks", False), "source_line_breaks"),
            comment_syntax=_coerce_comment_syntax(raw.get("comment_syntax", "html")),
            genre=genre,
            mattr_band=_coerce_band(_current_mattr_band(raw.get("mattr_band", defaults.mattr_band)),
                                    "mattr_band"),
            # An explicit mtld_band still wins: someone who has measured their
            # own corpus should not be overruled by a genre label.
            mtld_band=_coerce_band(raw.get("mtld_band", GENRE_MTLD_BANDS[genre]),
                                   "mtld_band"),
            chapter_pattern=_coerce_str(raw.get("chapter_pattern", defaults.chapter_pattern),
                                        "chapter_pattern"),
            characters=_coerce_str_tuple(raw.get("characters", ()), "characters"),
            locations=_coerce_str_tuple(raw.get("locations", ()), "locations"),
            editor=_coerce_editor(raw.get("editor")),
            repo_tab=_coerce_repo_tab(raw.get("repo_tab")),
            discuss=_coerce_discuss(raw.get("discuss")),
            suggestions=_coerce_suggestions(raw.get("suggestions")),
            group=_coerce_group(raw.get("group")),
            images=_coerce_images(raw.get("images")),
            story=_coerce_story(raw.get("story")),
            labels=_coerce_labels(raw.get("labels")),
            export=_coerce_export(raw.get("export")),
            max_backups=_coerce_int(raw.get("max_backups", defaults.max_backups), "max_backups"),
            callouts=_coerce_callouts(raw.get("callouts")),
            beatmap=_coerce_beatmap(raw.get("beatmap")),
            scene_image=_coerce_scene_image(raw.get("scene_image")),
            parts=_coerce_source_bool(raw.get("parts", False), "parts"),
            chapter_per_file=_coerce_source_bool(raw.get("chapter_per_file", False), "chapter_per_file"),
            natural_sort=_coerce_source_bool(raw.get("natural_sort", False), "natural_sort"),
            exclude_dirs=manuscript_exclusions(raw.get("exclude_dirs")),
            longform_index=_coerce_str(raw.get("longform_index", ""), "longform_index"),
        )

    def with_overrides(self, **kwargs: Any) -> "Config":
        """Return a new ``Config`` with the given fields replaced. Convenience
        for tests and the upcoming ``--config`` CLI overrides.
        """
        return replace(self, **kwargs)

    def save(self, repo_root: Path, *, unset: Iterable[str] = ()) -> None:
        """Write the configuration back to ``.proseview.yaml``.
        
        Uses ruamel.yaml to preserve existing comments or formatting. Keys in
        ``unset`` are removed from the file, so they fall back to their
        defaults again (an ``mtld_band`` to its genre's).
        """
        import ruamel.yaml
        path = repo_root / ".proseview.yaml"
        yaml = ruamel.yaml.YAML()
        yaml.preserve_quotes = True
        yaml.indent(mapping=2, sequence=4, offset=2)
        
        if path.exists():
            try:
                data = yaml.load(path)
            except Exception:
                data = {}
        else:
            data = {}
            
        if data is None:
            data = {}

        defaults = Config()
        if self.longform_index and not self.longform_title:
            data["longform_index"] = self.longform_index
        unset = set(unset)
        for key in unset:
            data.pop(key, None)

        from .vaults import _read_choice

        local = _read_choice(repo_root, data)
        for key in ("manuscript_path", "parts", "chapter_per_file", "natural_sort", "exclude_dirs", "characters_path"):
            value = getattr(self, key)
            # Unrelated settings saves must not publish local or inferred book settings.
            if (
                (key in local and (list(value) if isinstance(value, tuple) else value) == local[key])
                or (self.longform_title and key == "manuscript_path")
                or (key == "characters_path" and value == self.inferred_characters_path)
            ):
                continue
            if value != getattr(defaults, key) or key in data:
                data[key] = list(value) if isinstance(value, tuple) else value
        if self.target_words != defaults.target_words or "target_words" in data:
            data["target_words"] = self.target_words
        if self.daily_target != defaults.daily_target or "daily_target" in data:
            data["daily_target"] = self.daily_target
        for key in ("wrap_width", "wrap_on_save", "source_line_numbers", "source_line_number_style", "source_line_breaks", "comment_syntax"):
            if getattr(self, key) != getattr(defaults, key) or key in data:
                data[key] = getattr(self, key)
        if self.max_backups != defaults.max_backups or "max_backups" in data:
            data["max_backups"] = self.max_backups
        if self.genre != defaults.genre or "genre" in data:
            data["genre"] = self.genre
        if (self.mattr_band != defaults.mattr_band or "mattr_band" in data) and "mattr_band" not in unset:
            data["mattr_band"] = list(self.mattr_band)
        
        default_mtld = GENRE_MTLD_BANDS.get(self.genre, defaults.mtld_band)
        if (self.mtld_band != default_mtld or "mtld_band" in data) and "mtld_band" not in unset:
            data["mtld_band"] = list(self.mtld_band)
        discuss = data.get("discuss")
        if not isinstance(discuss, dict):
            discuss = {}
        if self.discuss.selection_presets or "selection_presets" in discuss:
            discuss["selection_presets"] = list(self.discuss.selection_presets)
        for key, value in (
            ("agent", self.discuss.agent),
            ("include_frontmatter", self.discuss.include_frontmatter),
            ("include_adjacent_scenes", self.discuss.include_adjacent_scenes),
            ("include_beatmap", self.discuss.include_beatmap),
            ("developer_instructions", self.discuss.developer_instructions),
            ("skill_prompts", dict(self.discuss.skill_prompts)),
        ):
            if value != getattr(defaults.discuss, key) and value != {}:
                discuss[key] = value
            else:
                discuss.pop(key, None)
        if discuss:
            data["discuss"] = discuss
        elif "discuss" in data:
            del data["discuss"]
        # Only what differs from the defaults is written, so a book that
        # changes nothing keeps no suggestions block at all.
        suggestions = {
            key: value for key, value in (
                ("instructions", self.suggestions.instructions),
                ("context", self.suggestions.context),
                ("prompt", self.suggestions.prompt),
                ("pass_prompts", dict(self.suggestions.pass_prompts)),
            )
            if value != getattr(defaults.suggestions, key) and value != {}
        }
        if suggestions:
            data["suggestions"] = suggestions
        elif "suggestions" in data:
            del data["suggestions"]

        # Update owned fields in place so names/roles do not discard other
        # tools' group metadata or YAML comments.
        group = data.get("group")
        if not isinstance(group, dict):
            group = {}
        for key, value in (
            ("critic1_prompt", self.group.critic1_prompt),
            ("critic2_prompt", self.group.critic2_prompt),
            ("critic3_prompt", self.group.critic3_prompt),
            ("preset_prompts", dict(self.group.preset_prompts)),
            ("critic1_name", self.group.critic1_name),
            ("critic2_name", self.group.critic2_name),
            ("critic3_name", self.group.critic3_name),
            ("moderator_name", self.group.moderator_name),
            ("include_frontmatter", self.group.include_frontmatter),
            ("instructions", self.group.instructions),
        ):
            if value != getattr(defaults.group, key) and value != {}:
                group[key] = value
            else:
                group.pop(key, None)
        if group:
            data["group"] = group
        elif "group" in data:
            del data["group"]

        beatmap = {
            key: value for key, value in (
                ("agent", self.beatmap.agent),
                ("model", self.beatmap.model),
                ("placement", self.beatmap.placement),
                ("target_beats", self.beatmap.target_beats),
                ("moments_per_beat", self.beatmap.moments_per_beat),
                ("title_style", self.beatmap.title_style),
                ("instructions", self.beatmap.instructions),
                ("prompt", self.beatmap.prompt),
                ("tension_rubric", self.beatmap.tension_rubric),
                ("max_links", self.beatmap.max_links),
                ("max_open_setups", self.beatmap.max_open_setups),
                ("max_threads", self.beatmap.max_threads),
            )
            if value != getattr(defaults.beatmap, key) and value != "" and value != {}
        }
        if beatmap:
            data["beatmap"] = beatmap
        elif "beatmap" in data:
            del data["beatmap"]

        from ruamel.yaml.scalarstring import DoubleQuotedScalarString
        scene_image = {
            key: (DoubleQuotedScalarString(value) if key == "aspect_ratio" else value)
            for key, value in (
                ("agent", self.scene_image.agent),
                ("model", self.scene_image.model),
                ("style_preset", self.scene_image.style_preset),
                ("style", self.scene_image.style),
                ("aspect_ratio", self.scene_image.aspect_ratio),
                ("assets_dir", self.scene_image.assets_dir),
                ("width", self.scene_image.width),
                ("include_frontmatter", self.scene_image.include_frontmatter),
                ("include_characters", self.scene_image.include_characters),
                ("instructions", self.scene_image.instructions),
                ("prompt", self.scene_image.prompt),
            )
            if value != getattr(defaults.scene_image, key) and value != ""
        }
        if scene_image:
            data["scene_image"] = scene_image
        elif "scene_image" in data:
            del data["scene_image"]

        if self.labels.palette:
            labels_block = data.get("labels")
            if not isinstance(labels_block, dict):
                labels_block = {}
            labels_block["palette"] = dict(self.labels.palette)
            data["labels"] = labels_block
        elif isinstance(data.get("labels"), dict):
            data["labels"].pop("palette", None)
            if not data["labels"]:
                del data["labels"]
        elif "labels" in data:
            del data["labels"]

        with path.open("w", encoding="utf-8") as f:
            yaml.dump(data, f)


def add_repo_tab_folder(repo_root: Path, folder: str) -> list[str]:
    """Add *folder* to ``repo_tab.folders`` in ``.proseview.yaml``, preserving formatting.

    Creates ``.proseview.yaml`` if missing, or updates existing file.
    Returns the updated list of folders.
    """
    import ruamel.yaml

    folder_clean = str(folder or "").strip().strip("/").replace("\\", "/")
    if not folder_clean or folder_clean.startswith(".") or ".." in folder_clean or "/" in folder_clean:
        raise ValueError(f"Invalid folder name: {folder!r}")

    path = repo_root / ".proseview.yaml"
    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)

    if path.exists():
        try:
            data = yaml.load(path)
        except Exception:
            data = {}
    else:
        data = {}

    if not isinstance(data, dict):
        data = {}

    repo_tab = data.get("repo_tab")
    if not isinstance(repo_tab, dict):
        repo_tab = {}
        data["repo_tab"] = repo_tab

    existing = repo_tab.get("folders")
    if isinstance(existing, (list, tuple)):
        current_folders = [str(x).strip() for x in existing if str(x).strip()]
    else:
        current_folders = list(DEFAULT_REPO_TAB_FOLDERS)

    if folder_clean not in current_folders:
        current_folders.append(folder_clean)

    repo_tab["folders"] = current_folders

    with path.open("w", encoding="utf-8") as f:
        yaml.dump(data, f)

    return current_folders


def render_characters_path_update(original: str, characters_path: str) -> str:
    """Return *original* ``.proseview.yaml`` text with ``characters_path`` updated.

    Uses ruamel.yaml so comments, quotes, and unrelated formatting are preserved.
    """
    import io
    import ruamel.yaml

    value = str(characters_path or "").strip().replace("\\", "/").strip("/")
    if not value or value == "." or ".." in value.split("/"):
        raise ValueError(f"Invalid characters_path: {characters_path!r}")

    yaml = ruamel.yaml.YAML()
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)

    data = yaml.load(original) if original.strip() else {}
    if not isinstance(data, dict):
        data = {}
    data["characters_path"] = value
    buf = io.StringIO()
    yaml.dump(data, buf)
    return buf.getvalue()


class ConfigError(ValueError):
    """Raised when ``.proseview.yaml`` contains an invalid value for a known key."""


#: What a typical band can be set to: MATTR is a share of words, MTLD a
#: length in words.
BAND_LIMITS: dict[str, tuple[float, float]] = {"mattr_band": (0.0, 1.0), "mtld_band": (1.0, 1000.0)}


def validated_band(key: str, v: Any) -> tuple[float, float]:
    """A band from Settings: two numbers within :data:`BAND_LIMITS`, low first."""
    low, high = _coerce_band(list(v) if isinstance(v, (list, tuple)) else v, key)
    floor, ceiling = BAND_LIMITS[key]
    if not (floor <= low < high <= ceiling):
        raise ConfigError(f"{key!r} must be two numbers from {floor:g} to {ceiling:g}, the lower first")
    return (low, high)


def book_config_keys(repo_root: Path) -> set[str]:
    """The top-level keys the book's own ``.proseview.yaml`` sets."""
    path = repo_root / ".proseview.yaml"
    if not path.exists():
        return set()
    return set(_parse_yaml(path.read_text(encoding="utf-8-sig")))


#: The word-variety presets Settings offers, one per genre, by short name.
VARIETY_PRESET_LABELS: dict[str, str] = {
    "childrens": "Children's",
    "contemporary": "Contemporary",
    "literary": "Literary",
    "speculative": "Fantasy / sci-fi",
}


def lexical_bands(cfg: Config, repo_root: Path) -> dict[str, Any]:
    """The typical Variety (MATTR) and MTLD ranges in use, where each comes
    from (the book's own setting, or the default, by genre for MTLD), and
    which Settings → Word variety preset they are: the genre when the book
    sets no ranges or sets a genre's own, else "custom"."""
    keys = book_config_keys(repo_root)
    mattr_default = Config().mattr_band
    if not keys & {"mattr_band", "mtld_band"}:
        preset = cfg.genre
    else:
        # Ranges a book set by hand that are a genre's own read as that genre.
        preset = next((g for g, band in GENRE_MTLD_BANDS.items()
                       if cfg.mattr_band == mattr_default and cfg.mtld_band == band), "custom")
    return {
        "mattr": list(cfg.mattr_band),
        "mtld": list(cfg.mtld_band),
        "mattrSource": "book" if "mattr_band" in keys and cfg.mattr_band != mattr_default else "default",
        "mtldSource": "book" if "mtld_band" in keys else "genre",
        "genre": GENRE_LABELS.get(cfg.genre, cfg.genre),
        "preset": preset,
        # What the ranges are called: the preset's name, or the book's own.
        "label": VARIETY_PRESET_LABELS.get(preset, "your custom range"),
        "mattrDefault": list(mattr_default),
        "presets": [{"id": g, "label": label, "mtld": list(GENRE_MTLD_BANDS[g])}
                    for g, label in VARIETY_PRESET_LABELS.items()],
    }


def _coerce_wrap_width(value: Any) -> int:
    from .wrapping import validate_width
    try:
        return validate_width(value)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc


def _coerce_wrap_on_save(value: Any) -> bool:
    if not isinstance(value, bool):
        raise ConfigError("wrap_on_save must be true or false")
    return value


def _coerce_source_bool(value: Any, key: str) -> bool:
    if not isinstance(value, bool):
        raise ConfigError(f"{key} must be true or false")
    return value


def _coerce_source_line_number_style(value: Any) -> str:
    if value not in ("first", "range"):
        raise ConfigError("source_line_number_style must be first or range")
    return value


def _coerce_comment_syntax(value: Any) -> str:
    if value not in ("html", "obsidian"):
        raise ConfigError("comment_syntax must be html or obsidian")
    return value


def _config_field_names() -> tuple[str, ...]:
    return (
        "manuscript_path", "characters_path", "skills_path",
        "parts", "chapter_per_file", "natural_sort", "exclude_dirs", "longform_index",
        "target_words", "daily_target", "wrap_width", "wrap_on_save",
        "source_line_numbers", "source_line_number_style", "source_line_breaks",
        "comment_syntax",
        "genre", "mattr_band", "mtld_band", "chapter_pattern",
        "characters", "locations", "editor", "repo_tab", "story", "labels", "images",
        "discuss", "suggestions", "group", "export", "max_backups", "callouts",
        "beatmap",
        "scene_image",
    )


def _coerce_scene_image(v: Any) -> SceneImageConfig:
    if v is None:
        return SceneImageConfig()
    if not isinstance(v, dict):
        raise ConfigError(f"'scene_image' must be a mapping, got {type(v).__name__}: {v!r}")
    defaults = SceneImageConfig()
    agent = str(v.get("agent", defaults.agent) or defaults.agent).strip().lower()
    if agent not in DISCUSS_AGENTS:
        agent = defaults.agent
    model = str(v.get("model", "") or "").strip()
    style_preset = str(v.get("style_preset", defaults.style_preset) or defaults.style_preset).strip().lower()
    if style_preset not in SCENE_IMAGE_STYLE_PRESETS:
        style_preset = defaults.style_preset
    style = str(v.get("style", "") or "").strip()[:2000]
    raw_aspect = v.get("aspect_ratio", defaults.aspect_ratio)
    # YAML 1.1 parsers decode unquoted ratios like `3:2` as sexagesimal ints (3*60+2=182).
    if isinstance(raw_aspect, int) and not isinstance(raw_aspect, bool):
        sexagesimal_map = {969: "16:9", 182: "3:2", 243: "4:3", 61: "1:1"}
        aspect_ratio = sexagesimal_map.get(raw_aspect, defaults.aspect_ratio)
    else:
        aspect_ratio = str(raw_aspect or defaults.aspect_ratio).strip()
    if aspect_ratio not in SCENE_IMAGE_ASPECT_RATIOS:
        aspect_ratio = defaults.aspect_ratio
    raw_assets_dir = str(v.get("assets_dir", defaults.assets_dir) or defaults.assets_dir).strip().replace("\\", "/")
    assets_dir = raw_assets_dir.rstrip("/") or defaults.assets_dir
    if ".." in Path(assets_dir).parts:
        assets_dir = defaults.assets_dir
    raw_width = v.get("width", defaults.width)
    try:
        width = int(raw_width)
    except (TypeError, ValueError):
        width = defaults.width
    width = max(120, min(1600, width))
    include_frontmatter = bool(v.get("include_frontmatter", defaults.include_frontmatter)) if "include_frontmatter" in v else defaults.include_frontmatter
    include_characters = bool(v.get("include_characters", defaults.include_characters)) if "include_characters" in v else defaults.include_characters
    instructions = bool(v.get("instructions", defaults.instructions)) if "instructions" in v else defaults.instructions
    prompt = str(v.get("prompt", "") or "").strip()[:SUGGESTION_PROMPT_MAX]
    return SceneImageConfig(
        agent=agent,
        model=model,
        style_preset=style_preset,
        style=style,
        aspect_ratio=aspect_ratio,
        assets_dir=assets_dir,
        width=width,
        include_frontmatter=include_frontmatter,
        include_characters=include_characters,
        instructions=instructions,
        prompt=prompt,
    )


def _coerce_beatmap(v: Any) -> BeatMapConfig:
    if v is None:
        return BeatMapConfig()
    if not isinstance(v, dict):
        raise ConfigError(f"'beatmap' must be a mapping, got {type(v).__name__}: {v!r}")
    agent = str(v.get("agent", "claude")).strip().lower()
    if agent not in DISCUSS_AGENTS:
        agent = "claude"
    placement = str(v.get("placement", "vertical")).strip().lower()
    if placement not in {"vertical", "horizontal"}:
        placement = "vertical"
    model = str(v.get("model", "")).strip()
    target_beats = str(v.get("target_beats", "auto")).strip() or "auto"
    moments_per_beat = str(v.get("moments_per_beat", "auto")).strip() or "auto"
    title_style = str(v.get("title_style", "short")).strip().lower() or "short"
    if title_style not in {"short", "descriptive", "sentence"}:
        title_style = "short"
    instructions = bool(v.get("instructions", True)) if "instructions" in v else True
    prompt = str(v.get("prompt", "") or "").strip()
    tension_rubric = str(v.get("tension_rubric", "") or "").strip()
    return BeatMapConfig(
        max_links=beatmap_limit(v.get("max_links"), "max_links"),
        max_open_setups=beatmap_limit(v.get("max_open_setups"), "max_open_setups"),
        max_threads=beatmap_limit(v.get("max_threads"), "max_threads"),
        agent=agent,
        model=model,
        placement=placement,
        target_beats=target_beats,
        moments_per_beat=moments_per_beat,
        title_style=title_style,
        instructions=instructions,
        prompt=prompt,
        tension_rubric=tension_rubric,
    )


def _coerce_callouts(v: Any) -> CalloutColours:
    try:
        return parse_colours(v, ".proseview.yaml")
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc


def _coerce_genre(v: Any) -> str:
    """Genre is a label the writer sets, never something Proseview infers.

    A guess here would be worse than the old fixed band: it would look
    authoritative while being wrong. Alice in Wonderland has a median MTLD of
    77.7, which lands in the contemporary range rather than the children's one
    the shelf label would predict.
    """
    if v is None:
        return DEFAULT_GENRE
    if not isinstance(v, str):
        raise ConfigError(f"genre: expected one of {sorted(GENRE_MTLD_BANDS)}, got {v!r}")
    key = v.strip().lower().replace("'", "").replace("_", "").replace(" ", "")
    aliases = {"children": "childrens", "middlegrade": "childrens", "mg": "childrens",
               "commercial": "contemporary", "historical": "literary",
               "fantasy": "speculative", "scifi": "speculative",
               "sciencefiction": "speculative"}
    key = aliases.get(key, key)
    if key not in GENRE_MTLD_BANDS:
        raise ConfigError(f"genre: expected one of {sorted(GENRE_MTLD_BANDS)}, got {v!r}")
    return key


def _coerce_str(v: Any, key: str) -> str:
    if isinstance(v, str):
        return v
    raise ConfigError(f"{key!r} must be a string, got {type(v).__name__}: {v!r}")


def _coerce_int(v: Any, key: str) -> int:
    if isinstance(v, bool):
        raise ConfigError(f"{key!r} must be an integer, got bool")
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    raise ConfigError(f"{key!r} must be an integer, got {type(v).__name__}: {v!r}")


def _coerce_float(v: Any, key: str) -> float:
    if isinstance(v, bool):
        raise ConfigError(f"{key!r} entries must be numbers, got bool")
    if isinstance(v, (int, float)):
        return float(v)
    raise ConfigError(f"{key!r} entries must be numbers, got {type(v).__name__}: {v!r}")


def _coerce_band(v: Any, key: str) -> tuple[float, float]:
    if isinstance(v, tuple) and len(v) == 2:
        return (_coerce_float(v[0], key), _coerce_float(v[1], key))
    if isinstance(v, list):
        if len(v) != 2:
            raise ConfigError(f"{key!r} must be a 2-element list, got {len(v)} elements")
        return (_coerce_float(v[0], key), _coerce_float(v[1], key))
    raise ConfigError(f"{key!r} must be a 2-element list, got {type(v).__name__}: {v!r}")


def _coerce_str_tuple(v: Any, key: str) -> tuple[str, ...]:
    if isinstance(v, tuple):
        return tuple(_coerce_str(x, key) for x in v)
    if isinstance(v, list):
        return tuple(_coerce_str(x, key) for x in v)
    if v is None:
        return ()
    raise ConfigError(f"{key!r} must be a list of strings, got {type(v).__name__}: {v!r}")


def manuscript_exclusions(value: Any) -> tuple[str, ...]:
    """Normalize directory paths relative to the manuscript."""
    paths = []
    for item in _coerce_str_tuple(value, "exclude_dirs"):
        path = item.strip().replace("\\", "/").rstrip("/")
        if not path or path.startswith("/") or ":" in path or any(
            part in {"", ".", ".."} for part in path.split("/")
        ):
            raise ConfigError("exclude_dirs entries must be relative directory paths within the manuscript")
        paths.append(path)
    return tuple(dict.fromkeys(paths))


def _coerce_editor(v: Any) -> EditorConfig:
    defaults = EditorConfig()
    if v is None:
        return defaults
    if not isinstance(v, dict):
        raise ConfigError(f"'editor' must be a mapping, got {type(v).__name__}: {v!r}")
    scheme = v.get("scheme", defaults.scheme)
    if not isinstance(scheme, str):
        raise ConfigError(f"'editor.scheme' must be a string, got {type(scheme).__name__}")
    if scheme not in BUILTIN_EDITOR_SCHEMES:
        allowed = ", ".join(sorted(BUILTIN_EDITOR_SCHEMES))
        raise ConfigError(f"'editor.scheme' must be one of {{{allowed}}}; got {scheme!r}")
    url_template = v.get("url_template", defaults.url_template)
    if url_template is not None and not isinstance(url_template, str):
        raise ConfigError("'editor.url_template' must be a string or null")
    if scheme == "custom" and not url_template:
        raise ConfigError("'editor.scheme: custom' requires 'editor.url_template'")
    if scheme == "custom" and url_template:
        candidate_prefix = url_template.lstrip().split(":", 1)[0]
        if any(ord(char) < 0x20 or ord(char) == 0x7f for char in candidate_prefix):
            raise ConfigError(
                "'editor.url_template' must not contain controls in its URL scheme"
            )
        candidate_scheme = candidate_prefix.lower()
        if candidate_scheme in {"javascript", "data", "vbscript"}:
            raise ConfigError(
                "'editor.url_template' must not use a browser-executable URL scheme"
            )
    return EditorConfig(scheme=scheme, url_template=url_template)


def _coerce_repo_tab(v: Any) -> RepoTabConfig:
    defaults = RepoTabConfig()
    if v is None:
        return defaults
    if not isinstance(v, dict):
        raise ConfigError(f"'repo_tab' must be a mapping, got {type(v).__name__}: {v!r}")
    folders_raw = v.get("folders", defaults.folders)
    folders = _coerce_str_tuple(folders_raw, "repo_tab.folders") if folders_raw else defaults.folders
    preview_raw = v.get("preview_max_bytes", defaults.preview_max_bytes)
    preview_max_bytes = _coerce_int(preview_raw, "repo_tab.preview_max_bytes")
    if preview_max_bytes <= 0:
        raise ConfigError("'repo_tab.preview_max_bytes' must be a positive integer")
    return RepoTabConfig(folders=folders, preview_max_bytes=preview_max_bytes)


def _coerce_discuss(v: Any) -> DiscussConfig:
    if v is None:
        return DiscussConfig()
    if not isinstance(v, dict):
        raise ConfigError(f"'discuss' must be a mapping, got {type(v).__name__}: {v!r}")
    raw_presets = v.get("selection_presets", ())
    if not isinstance(raw_presets, (list, tuple)):
        raise ConfigError("'discuss.selection_presets' must be a list of strings")

    presets: list[str] = []
    for raw in raw_presets:
        if not isinstance(raw, str) or not raw.strip():
            raise ConfigError("'discuss.selection_presets' entries must be non-empty strings")
        value = raw.strip()
        if len(value) > DISCUSS_SELECTION_PRESET_LENGTH_MAX:
            raise ConfigError(
                "'discuss.selection_presets' entries must be at most "
                f"{DISCUSS_SELECTION_PRESET_LENGTH_MAX} characters"
            )
        if value not in presets:
            presets.append(value)
    if len(presets) > DISCUSS_SELECTION_PRESET_MAX:
        raise ConfigError(
            f"'discuss.selection_presets' supports at most {DISCUSS_SELECTION_PRESET_MAX} entries"
        )
    defaults = DiscussConfig()
    agent = v.get("agent", defaults.agent)
    if not isinstance(agent, str) or agent.strip().lower() not in DISCUSS_AGENTS:
        raise ConfigError(
            "'discuss.agent' must be one of " + ", ".join(DISCUSS_AGENTS) + f", got {agent!r}"
        )
    for key in ("include_frontmatter", "include_adjacent_scenes", "include_beatmap"):
        if key in v and not isinstance(v[key], bool):
            raise ConfigError(f"'discuss.{key}' must be true or false")
    developer_instructions = v.get("developer_instructions", "") or ""
    if not isinstance(developer_instructions, str) or len(developer_instructions) > DISCUSS_PROMPT_MAX:
        raise ConfigError(f"'discuss.developer_instructions' must be text of at most {DISCUSS_PROMPT_MAX} characters")
    raw_skills = v.get("skill_prompts") or {}
    if not isinstance(raw_skills, dict):
        raise ConfigError("'discuss.skill_prompts' must be a mapping of action id to text")
    skill_prompts: list[tuple[str, str]] = []
    for key, text in raw_skills.items():
        if not isinstance(key, str) or not isinstance(text, str) or len(text) > DISCUSS_PROMPT_MAX:
            raise ConfigError("'discuss.skill_prompts' entries must be text")
        skill_prompts.append((key, text))
    return DiscussConfig(
        selection_presets=tuple(presets),
        agent=agent.strip().lower(),
        include_frontmatter=v.get("include_frontmatter", defaults.include_frontmatter),
        include_adjacent_scenes=v.get("include_adjacent_scenes", defaults.include_adjacent_scenes),
        include_beatmap=v.get("include_beatmap", defaults.include_beatmap),
        developer_instructions=developer_instructions,
        skill_prompts=tuple(sorted(skill_prompts)),
    )


def _coerce_suggestions(v: Any) -> SuggestionsConfig:
    if v is None:
        return SuggestionsConfig()
    if not isinstance(v, dict):
        raise ConfigError(f"'suggestions' must be a mapping, got {type(v).__name__}: {v!r}")
    defaults = SuggestionsConfig()
    # A ``characters`` key from an earlier version is ignored.
    if "instructions" in v and not isinstance(v["instructions"], bool):
        raise ConfigError("'suggestions.instructions' must be true or false")
    context = v.get("context", defaults.context)
    if context not in SUGGESTION_CONTEXTS:
        raise ConfigError("'suggestions.context' must be one of " + ", ".join(SUGGESTION_CONTEXTS))
    prompt = v.get("prompt", "") or ""
    if not isinstance(prompt, str) or len(prompt) > SUGGESTION_PROMPT_MAX:
        raise ConfigError(f"'suggestions.prompt' must be text of at most {SUGGESTION_PROMPT_MAX} characters")
    raw_passes = v.get("pass_prompts") or {}
    if not isinstance(raw_passes, dict):
        raise ConfigError("'suggestions.pass_prompts' must be a mapping of check to text")
    passes: list[tuple[str, str]] = []
    for key, text in raw_passes.items():
        if not isinstance(key, str) or not isinstance(text, str) or len(text) > SUGGESTION_PROMPT_MAX:
            raise ConfigError("'suggestions.pass_prompts' entries must be text")
        passes.append((key, text))
    return SuggestionsConfig(
        instructions=v.get("instructions", defaults.instructions),
        context=context,
        prompt=prompt,
        pass_prompts=tuple(sorted(passes)),
    )


def _coerce_group(v: Any) -> GroupConfig:
    if v is None:
        return GroupConfig()
    if not isinstance(v, dict):
        raise ConfigError(f"'group' must be a mapping, got {type(v).__name__}: {v!r}")
    defaults = GroupConfig()
    names: dict[str, str] = {}
    for key in ("critic1_name", "critic2_name", "critic3_name", "moderator_name"):
        name = v.get(key, getattr(defaults, key))
        if not isinstance(name, str) or len(name.strip()) > GROUP_DISPLAY_NAME_MAX:
            raise ConfigError(f"'group.{key}' must be a display name of at most {GROUP_DISPLAY_NAME_MAX} characters")
        names[key] = name.strip() or getattr(defaults, key)
    critic1_prompt = v.get("critic1_prompt", "") or ""
    critic2_prompt = v.get("critic2_prompt", "") or ""
    critic3_prompt = v.get("critic3_prompt", "") or ""
    for pkey, pval in (("critic1_prompt", critic1_prompt), ("critic2_prompt", critic2_prompt), ("critic3_prompt", critic3_prompt)):
        if not isinstance(pval, str) or len(pval) > SUGGESTION_PROMPT_MAX:
            raise ConfigError(f"'group.{pkey}' must be text of at most {SUGGESTION_PROMPT_MAX} characters")
    raw_presets = v.get("preset_prompts") or {}
    if not isinstance(raw_presets, dict):
        raise ConfigError("'group.preset_prompts' must be a mapping of preset id to text")
    presets: list[tuple[str, str]] = []
    for key, text in raw_presets.items():
        if not isinstance(key, str) or not isinstance(text, str) or len(text) > SUGGESTION_PROMPT_MAX:
            raise ConfigError("'group.preset_prompts' entries must be text")
        presets.append((key, text))
    if "include_frontmatter" in v and not isinstance(v["include_frontmatter"], bool):
        raise ConfigError("'group.include_frontmatter' must be true or false")
    instructions = v.get("instructions", "") or ""
    if not isinstance(instructions, str) or len(instructions) > DISCUSS_PROMPT_MAX:
        raise ConfigError(f"'group.instructions' must be text of at most {DISCUSS_PROMPT_MAX} characters")
    return GroupConfig(
        critic1_prompt=critic1_prompt,
        critic2_prompt=critic2_prompt,
        critic3_prompt=critic3_prompt,
        preset_prompts=tuple(sorted(presets)),
        include_frontmatter=v.get("include_frontmatter", defaults.include_frontmatter),
        instructions=instructions,
        **names,
    )


def _coerce_images(v: Any) -> ImagesConfig:
    defaults = ImagesConfig()
    if v is None:
        return defaults
    # `images: off` is the shorthand people will reach for first.
    if isinstance(v, str):
        return ImagesConfig(mode=_validated_image_mode(v))
    if isinstance(v, bool):
        return ImagesConfig(mode="all" if v else "off")
    if not isinstance(v, dict):
        raise ConfigError(f"'images' must be a mapping, string, or boolean, got {v!r}")
    mode = _validated_image_mode(v.get("mode", defaults.mode))
    remote_raw = v.get("remote_in_agent_output", defaults.remote_in_agent_output)
    if not isinstance(remote_raw, bool):
        raise ConfigError("'images.remote_in_agent_output' must be true or false")
    return ImagesConfig(mode=mode, remote_in_agent_output=remote_raw)


def _validated_image_mode(v: Any) -> str:
    if not isinstance(v, str) or v.strip().lower() not in IMAGE_MODES:
        raise ConfigError(f"'images.mode' must be one of {', '.join(IMAGE_MODES)}; got {v!r}")
    return v.strip().lower()


def _parse_yaml(text: str) -> dict[str, Any]:
    """Parse ``.proseview.yaml`` text using PyYAML's safe loader.

    Returns an empty dict for empty input. Raises :class:`ConfigError`
    if the file isn't a top-level mapping or if PyYAML rejects the
    syntax.
    """
    import yaml

    if not text.strip():
        return {}
    try:
        loaded = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML: {exc}") from exc
    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise ConfigError(
            f"top-level YAML must be a mapping, got {type(loaded).__name__}"
        )
    return loaded


def _coerce_story(v: Any) -> StoryConfig:
    defaults = StoryConfig()
    if v is None:
        return defaults
    if not isinstance(v, dict):
        raise ConfigError(f"'story' must be a mapping, got {type(v).__name__}: {v!r}")
    thread_field = v.get("thread_field")
    day_field = v.get("day_field")
    label_field = v.get("label_field")
    return StoryConfig(
        thread_field=_coerce_str(thread_field, "story.thread_field").strip() or defaults.thread_field if thread_field is not None else defaults.thread_field,
        day_field=_coerce_str(day_field, "story.day_field").strip() or defaults.day_field if day_field is not None else defaults.day_field,
        label_field=_coerce_str(label_field, "story.label_field").strip() or defaults.label_field if label_field is not None else defaults.label_field,
    )


_LABEL_HEX_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def label_color_slot(token: str) -> int | None:
    """Return Story color slot ``0..7`` for a named color or ``c0``..``c7`` token."""
    return LABEL_COLOR_TO_SLOT.get(str(token or "").strip().lower())


def normalize_label_color(val: Any, name: str = "color") -> str:
    """Validate and normalize a ``labels.palette`` value to a named color or ``#rrggbb``."""
    names_hint = ", ".join(LABEL_COLORS)
    if not isinstance(val, str):
        raise ConfigError(
            f"labels.palette.{name} must be a color name ({names_hint}), c0..c7, or #hex, got {val!r}"
        )
    token = val.strip()
    slot = LABEL_COLOR_TO_SLOT.get(token.lower())
    if slot is not None:
        return LABEL_COLORS[slot]
    if _LABEL_HEX_RE.match(token):
        hex_body = token[1:].lower()
        if len(hex_body) == 3:
            hex_body = "".join(ch * 2 for ch in hex_body)
        return "#" + hex_body
    raise ConfigError(
        f"labels.palette.{name} must be a color name ({names_hint}), c0..c7, or #hex, got {val!r}"
    )


def _coerce_labels(v: Any) -> LabelsConfig:
    if v is None:
        return LabelsConfig()
    if not isinstance(v, dict):
        raise ConfigError(f"'labels' must be a mapping, got {type(v).__name__}: {v!r}")
    unknown = set(v) - {"palette"}
    if unknown:
        raise ConfigError(f"unknown key(s) in 'labels': {sorted(unknown)}")
    raw_palette = v.get("palette")
    if raw_palette is None:
        return LabelsConfig()
    if not isinstance(raw_palette, dict):
        raise ConfigError(f"'labels.palette' must be a mapping, got {type(raw_palette).__name__}: {raw_palette!r}")
    entries: list[tuple[str, str]] = []
    for key, val in raw_palette.items():
        if key is None or isinstance(key, bool):
            raise ConfigError("labels.palette keys must be non-empty strings")
        name = str(key).strip()
        if not name:
            raise ConfigError("labels.palette keys must be non-empty strings")
        entries.append((name, normalize_label_color(val, name)))
    return LabelsConfig(palette=tuple(entries))


def _coerce_export(v: Any) -> ExportConfig:
    if v is None:
        return ExportConfig()
    if not isinstance(v, dict):
        raise ConfigError("export must be a mapping")
    scene_titles = v.get("scene_titles")
    if scene_titles is not None and not isinstance(scene_titles, bool):
        raise ConfigError("export.scene_titles must be true or false")
    raw_selections = v.get("selections") or {}
    if not isinstance(raw_selections, dict):
        raise ConfigError("export.selections must map a name to its chapters and scenes")
    selections = tuple(
        _coerce_export_selection(str(name), body) for name, body in raw_selections.items()
    )
    recto = v.get("recto_chapters")
    if recto is not None and not isinstance(recto, bool):
        raise ConfigError("export.recto_chapters must be true or false")
    fmt = _coerce_str(v.get("format", ""), "export.format").strip().lower()
    if fmt and fmt not in EXPORT_FORMATS:
        raise ConfigError(f"export.format must be one of {', '.join(EXPORT_FORMATS)}")
    epub_version = _coerce_str(v.get("epub_version", ""), "export.epub_version").strip().lower()
    if epub_version and epub_version not in EXPORT_EPUB_VERSIONS:
        raise ConfigError(f"export.epub_version must be one of {', '.join(EXPORT_EPUB_VERSIONS)}")
    return ExportConfig(
        identifier=_coerce_str(v.get("identifier", ""), "export.identifier").strip(),
        style=_coerce_str(v.get("style", ""), "export.style").strip(),
        scene_titles=scene_titles,
        selections=selections,
        title=_coerce_str(v.get("title", ""), "export.title").strip(),
        subtitle=_coerce_str(v.get("subtitle", ""), "export.subtitle").strip(),
        author=_coerce_str(v.get("author", ""), "export.author").strip(),
        language=_coerce_str(v.get("language", ""), "export.language").strip(),
        epub_version=epub_version,
        cover_image=_coerce_str(v.get("cover_image", ""), "export.cover_image").strip(),
        format=fmt,
        trim=_coerce_str(v.get("trim", ""), "export.trim").strip().lower(),
        paper=_coerce_str(v.get("paper", ""), "export.paper").strip().lower(),
        font_size=_coerce_str(v.get("font_size") or v.get("point_size") or "", "export.font_size").strip().lower(),
        point_size=_coerce_str(v.get("font_size") or v.get("point_size") or "", "export.point_size").strip().lower(),
        recto_chapters=recto,
        contact=_coerce_str(v.get("contact", ""), "export.contact").strip(),
        copyright_page=_coerce_optional_bool(v.get("copyright_page"), "export.copyright_page"),
        isbn=_coerce_str(v.get("isbn", ""), "export.isbn").strip(),
        dedication=_coerce_str(v.get("dedication", ""), "export.dedication").strip(),
        also_by=_coerce_lines(v.get("also_by", ""), "export.also_by"),
        matter_files=_coerce_optional_bool(v.get("matter_files"), "export.matter_files"),
    )


def _coerce_lines(v: Any, key: str) -> str:
    """A list of lines, or one string with a line each, as one string."""
    if isinstance(v, list):
        return "\n".join(str(item).strip() for item in v if str(item).strip())
    return _coerce_str(v or "", key).strip()


def _coerce_optional_bool(v: Any, key: str) -> bool | None:
    if v is not None and not isinstance(v, bool):
        raise ConfigError(f"{key} must be true or false")
    return v


def _export_tokens(v: Any, key: str) -> list[str]:
    """A YAML scalar or list of chapter/scene tokens, as strings."""
    if v is None:
        return []
    if isinstance(v, float) or (isinstance(v, list) and any(isinstance(i, float) for i in v)):
        # YAML reads 3.10 as the number 3.1, which would quietly pick the
        # wrong scene, so a chapter.scene number has to be written as text.
        raise ConfigError(f"{key}: put chapter.scene numbers in quotes, like '3.10'")
    if isinstance(v, (str, int)) and not isinstance(v, bool):
        return [str(v)]
    if isinstance(v, list) and all(
        isinstance(item, (str, int)) and not isinstance(item, bool) for item in v
    ):
        return [str(item) for item in v]
    raise ConfigError(f"{key} must be a name, a number, or a list of them")


def _coerce_export_selection(name: str, v: Any) -> ExportSelection:
    key = f"export.selections.{name}"
    if not isinstance(v, dict):
        raise ConfigError(f"{key} must be a mapping with chapters, scenes, or items")
    order = str(v.get("order", "book")).strip().lower()
    if order not in EXPORT_SELECTION_ORDERS:
        raise ConfigError(f"{key}.order must be one of {', '.join(EXPORT_SELECTION_ORDERS)}")
    picks: list[tuple[str, str]] = []
    items = v.get("items")
    if items is not None:
        # The custom-order form: one {chapter: x} or {scene: y} per entry,
        # because two separate lists cannot say how they interleave.
        if not isinstance(items, list):
            raise ConfigError(f"{key}.items must be a list")
        for item in items:
            if not (isinstance(item, dict) and len(item) == 1):
                raise ConfigError(f"{key}.items entries look like `- chapter: 3` or `- scene: ch01/01-opening`")
            (kind, token), = item.items()
            if kind not in {"chapter", "scene"}:
                raise ConfigError(f"{key}.items entries must be a chapter or a scene, not {kind!r}")
            picks += [(kind, t) for t in _export_tokens(token, f"{key}.items")]
    else:
        picks += [("chapter", t) for t in _export_tokens(v.get("chapters"), f"{key}.chapters")]
        picks += [("scene", t) for t in _export_tokens(v.get("scenes"), f"{key}.scenes")]
    if not picks:
        raise ConfigError(f"{key} picks no chapters or scenes")
    return ExportSelection(name=name, picks=tuple(picks), order=order)
