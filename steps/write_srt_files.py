"""Write language SRT files into episode folders."""

import logging
import re

from ..subtitle_context import Context
from . import step


logger = logging.getLogger(__name__)
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*]')


@step(depends_on=("align_subtitles",))
def write_srt_files(context: Context) -> None:
    """Write only timed SRT subtitle files."""
    srt_files_written = 0
    for episode in context.episodes:
        if episode.has_srt:
            continue
        if not any(
            subtitle.start_seconds is not None
            for items in episode.subtitles.values()
            for subtitle in items
        ):
            continue
        for language_code, subtitles in episode.subtitles.items():
            language_name = next(
                language.name for language in context.languages if language.code == language_code
            )
            safe_language_name = INVALID_FILENAME_CHARS.sub("_", language_name).strip(" .")
            output_path = context.tv_dir / episode.name / f"{safe_language_name}.srt"
            entries = []
            for subtitle in subtitles:
                if subtitle.start_seconds is None or subtitle.end_seconds is None:
                    continue
                entries.append(
                    f"{len(entries) + 1}\n{_format_timestamp(subtitle.start_seconds)} --> "
                    f"{_format_timestamp(subtitle.end_seconds)}\n{subtitle.text}"
                )
            if entries:
                output_path.write_text("\n\n".join(entries) + "\n", encoding="utf-8")
                srt_files_written += 1
                logger.info(
                    "Wrote %s (%d cues)",
                    output_path.relative_to(context.script_dir),
                    len(entries),
                )
    logger.info("Wrote %d subtitle SRT files", srt_files_written)


def _format_timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    whole_seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02},{milliseconds:03}"

