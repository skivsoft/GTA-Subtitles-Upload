"""Read existing episode subtitle YAML before subtitle extraction."""

from __future__ import annotations

import json
import logging
import re

from ..subtitle_context import Context
from . import step


logger = logging.getLogger(__name__)
TIMESTAMP_PATTERN = re.compile(
    r"^(?P<hours>\d{2,}):(?P<minutes>\d{2}):(?P<seconds>\d{2}),(?P<milliseconds>\d{3})$"
)
LANGUAGE_CODE_PATTERN = re.compile(r"^[a-z]{2}-[A-Z]{2}$", re.IGNORECASE)
WORD_PATTERN = re.compile(r"[\w']+", re.UNICODE)


@step(depends_on=("get_episodes",))
def read_subtitles_yaml(context: Context) -> None:
    """Load cue text and timestamps from each episode's subtitles.yaml."""

    for episode in context.episodes:
        path = context.tv_dir / episode.dir_name / "subtitles.yaml"
        if not path.is_file():
            continue
        episode.yaml_cues, episode.yaml_language_codes = _parse_yaml(
            path.read_text(encoding="utf-8-sig")
        )
        episode.yaml_has_timestamps = any(start and end for start, end, _ in episode.yaml_cues)
        episode.yaml_timings_plausible = _timings_are_plausible(episode.yaml_cues)
        logger.info(
            "Read %d cues from %s%s",
            len(episode.yaml_cues),
            path,
            " with timestamps" if episode.yaml_has_timestamps else " without timestamps",
        )


def _parse_yaml(contents: str) -> tuple[list[tuple[str | None, str | None, str]], set[str]]:
    """Parse the simple sequence-of-cues YAML format written by this pipeline."""
    cues = []
    language_codes = set()
    current: dict[str, str | None] | None = None
    for line in contents.splitlines():
        if line.startswith("- "):
            if current is not None:
                cues.append((current.get("start"), current.get("end"), current.get("text") or ""))
                language_codes.update(
                    key
                    for key, value in current.items()
                    if value and LANGUAGE_CODE_PATTERN.fullmatch(key)
                )
            current = {}
            line = line[2:]
        if current is None or ":" not in line:
            continue
        key, value = line.strip().split(":", 1)
        value = value.strip()
        if value.startswith('"'):
            current[key] = json.loads(value)
        elif value.casefold() in {"null", "~", ""}:
            current[key] = None
        else:
            current[key] = value
    if current is not None:
        cues.append((current.get("start"), current.get("end"), current.get("text") or ""))
        language_codes.update(
            key
            for key, value in current.items()
            if value and LANGUAGE_CODE_PATTERN.fullmatch(key)
        )
    for start, end, _ in cues:
        if start is not None:
            _validate_timestamp(start)
        if end is not None:
            _validate_timestamp(end)
    return cues, language_codes


def _timings_are_plausible(cues: list[tuple[str | None, str | None, str]]) -> bool:
    timed_cues = [(start, end, text) for start, end, text in cues if start and end]
    if not timed_cues:
        return False
    previous_start = -1.0
    for start, end, text in timed_cues:
        start_seconds = _timestamp_seconds(start)
        end_seconds = _timestamp_seconds(end)
        word_count = len(WORD_PATTERN.findall(text))
        if end_seconds <= start_seconds or start_seconds < previous_start:
            return False
        if end_seconds - start_seconds > max(8.0, word_count * 2.5):
            return False
        previous_start = start_seconds
    return True


def _timestamp_seconds(timestamp: str) -> float:
    hours, minutes, remainder = timestamp.split(":")
    seconds, milliseconds = remainder.replace(",", ".").split(".")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(milliseconds) / 1000


def _validate_timestamp(timestamp: str) -> None:
    if TIMESTAMP_PATTERN.fullmatch(timestamp) is None:
        raise ValueError(f"Invalid SRT timestamp in subtitles.yaml: {timestamp!r}")
