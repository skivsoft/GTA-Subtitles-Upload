"""Shared data structures for subtitle preparation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar
import tomllib


@dataclass
class Subtitle:
    """A subtitle line with its extracted order and optional media timings."""

    order_number: float
    text: str
    start_seconds: float | None = None
    end_seconds: float | None = None


@dataclass
class Episode:
    """An episode folder and its extracted subtitles."""

    dir_name: str
    episode_name: str
    table_id: str | None = None
    has_srt: bool = False
    subtitles: dict[str, list[Subtitle]] = field(default_factory=dict)
    yaml_cues: list[tuple[str | None, str | None, str]] = field(default_factory=list)
    yaml_has_timestamps: bool = False
    yaml_timings_plausible: bool = False
    yaml_language_codes: set[str] = field(default_factory=set)


@dataclass
class Language:
    """A language TSV available for subtitle extraction."""

    code: str
    path: Path
    name: str


@dataclass
class Context:
    """Data shared by all steps in the subtitle preparation pipeline."""

    M_COLOR: ClassVar[str] = "#808080"
    T_COLOR: ClassVar[str] = "#ff00ff"

    script_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent)
    config_path: Path | None = None
    tv_dir: Path = field(init=False)
    text_dir: Path = field(init=False)
    episodes: list[Episode] = field(default_factory=list)
    languages: list[Language] = field(default_factory=list)

    def __post_init__(self) -> None:
        config_path = self.config_path or self.script_dir / "subtitles.toml"
        config_text = config_path.read_text(encoding="utf-8-sig") if config_path.is_file() else ""
        config = tomllib.loads(config_text) if config_text else {}
        paths = config.get("paths", {})
        self.tv_dir = self._resolve_path(paths.get("tv", "../TV"), config_path.parent)
        self.text_dir = self._resolve_path(
            paths.get("text", "../GIT/gta6-text-lang"), config_path.parent
        )

    @staticmethod
    def _resolve_path(path: str, base_dir: Path) -> Path:
        resolved = Path(path).expanduser()
        if not resolved.is_absolute():
            resolved = base_dir / resolved
        return resolved.resolve()
