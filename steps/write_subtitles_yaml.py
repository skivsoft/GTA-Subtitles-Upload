"""Write timed subtitle cues for every available language to episode YAML files."""

from __future__ import annotations

import json
import logging

from ..subtitle_context import Context
from . import step


logger = logging.getLogger(__name__)


@step(depends_on=("align_subtitles",))
def write_subtitles_yaml(context: Context) -> None:
    """Write English cues, translations, and available timestamps to subtitles.yaml."""

    english = next(
        (language for language in context.languages if language.code.casefold() == "en-us"),
        next((language for language in context.languages if language.code.casefold().startswith("en-")), None),
    )
    if english is None:
        logger.warning("No English language TSV; skipping subtitles.yaml output")
        return

    written = 0
    for episode in context.episodes:
        subtitles = episode.subtitles.get(english.code, [])
        if not subtitles:
            continue
        subtitles_by_language = {
            language.code: {
                subtitle.order_number: subtitle
                for subtitle in episode.subtitles.get(language.code, [])
            }
            for language in context.languages
            if not _is_english_us(language.code) and language.code != english.code
        }
        items = []
        for subtitle in subtitles:
            lines = [
                f"- start: {_yaml_timestamp(subtitle.start_seconds)}",
                f"  end: {_yaml_timestamp(subtitle.end_seconds)}",
                f"  text: {json.dumps(subtitle.text, ensure_ascii=False)}",
            ]
            for language in context.languages:
                if _is_english_us(language.code) or language.code == english.code:
                    continue
                translated = subtitles_by_language[language.code].get(subtitle.order_number)
                if translated is not None and translated.text:
                    lines.append(
                        f"  {language.code}: {json.dumps(translated.text, ensure_ascii=False)}"
                    )
            items.append("\n".join(lines))
        path = context.tv_dir / episode.dir_name / "subtitles.yaml"
        path.write_text("\n\n".join(items) + "\n", encoding="utf-8")
        written += 1
        logger.info("Wrote %s (%d cues)", path, len(subtitles))
    logger.info("Wrote subtitles.yaml for %d episodes", written)


def _is_english_us(language_code: str) -> bool:
    return language_code.replace("_", "-").casefold() == "en-us"


def _yaml_timestamp(seconds: float | None) -> str:
    if seconds is None:
        return "null"
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1000)
    return json.dumps(f"{hours:02}:{minutes:02}:{whole_seconds:02},{milliseconds:03}")
