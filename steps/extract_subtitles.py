"""Extract and order episode subtitles for every discovered language."""

import csv
import logging
import re

from ..subtitle_context import Context, Subtitle
from . import step


logger = logging.getLogger(__name__)


@step(depends_on=("get_episodes", "get_languages"))
def extract_subtitles(context: Context) -> None:
    """Load matching story rows from each language TSV."""

    episode_by_name = {
        episode.name: episode for episode in context.episodes if not episode.has_srt
    }
    if not episode_by_name:
        logger.info("All episodes already have SRT files; skipping subtitle extraction")
        return
    label_patterns = {
        name: re.compile(rf"^{re.escape(name)}_(\d+(?:\.\d+)?)$")
        for name in episode_by_name
    }

    for language in context.languages:
        logger.info("Reading subtitles for %s from %s", language.code, language.path.name)
        matched_rows = 0
        matched_episodes = 0
        with language.path.open("r", encoding="utf-8-sig", newline="") as tsv_file:
            for row in csv.DictReader(tsv_file, delimiter="\t"):
                if row.get("group") != "story":
                    continue

                label = row.get("label", "")
                for name, pattern in label_patterns.items():
                    match = pattern.fullmatch(label)
                    if match:
                        if episode_by_name[name].has_srt:
                            break
                        episode_subtitles = episode_by_name[name].subtitles.setdefault(
                            language.code, []
                        )
                        if not episode_subtitles:
                            matched_episodes += 1
                        episode_subtitles.append(
                            Subtitle(float(match.group(1)), row.get("text", ""))
                        )
                        matched_rows += 1
                        break
        logger.info(
            "Extracted %d subtitle rows across %d episodes for %s",
            matched_rows,
            matched_episodes,
            language.code,
        )

    for episode in context.episodes:
        for subtitles in episode.subtitles.values():
            subtitles.sort(key=lambda subtitle: subtitle.order_number)
