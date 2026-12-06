"""Extract and order episode subtitles for every discovered language."""

import csv
import logging
import re

from ..subtitle_context import Context, Subtitle
from . import step


logger = logging.getLogger(__name__)


@step(depends_on=("get_episodes", "get_languages", "read_subtitles_yaml"))
def extract_subtitles(context: Context) -> None:
    """Load matching story rows from each language TSV."""

    episodes = [
        episode
        for episode in context.episodes
        if not episode.has_srt
        and (len(episode.yaml_language_codes) <= 1 or not episode.yaml_timings_plausible)
    ]
    skipped_yaml_episodes = [
        episode
        for episode in context.episodes
        if len(episode.yaml_language_codes) > 1 and episode.yaml_timings_plausible
    ]
    for episode in skipped_yaml_episodes:
        logger.info(
            "Skipping subtitle extraction for %s: subtitles.yaml already has translations",
            episode.dir_name,
        )
    if not episodes:
        logger.info("No episodes need subtitle extraction")
        return
    episodes_by_table_id = {
        episode.table_id: episode for episode in episodes if episode.table_id is not None
    }
    label_patterns = {
        episode.episode_name: (
            episode,
            re.compile(rf"^{re.escape(episode.episode_name)}_(\d+(?:\.\d+)?)$"),
        )
        for episode in episodes
        if episode.table_id is None
    }
    for language in context.languages:
        table_row_counts: dict[str, int] = {}
        logger.info("Reading subtitles for %s from %s", language.code, language.path.name)
        matched_rows = 0
        matched_episodes = 0
        with language.path.open("r", encoding="utf-8-sig", newline="") as tsv_file:
            for row in csv.DictReader(tsv_file, delimiter="\t"):
                if row.get("group") != "story":
                    continue

                table_id = row.get("table", "")
                episode = episodes_by_table_id.get(table_id)
                order_number = None
                if episode is not None:
                    table_row_counts[table_id] = table_row_counts.get(table_id, 0) + 1
                    order_number = float(table_row_counts[table_id])
                else:
                    label = row.get("label", "")
                    for episode, pattern in label_patterns.values():
                        match = pattern.fullmatch(label)
                        if match:
                            order_number = float(match.group(1))
                            break
                if episode is not None and order_number is not None:
                    episode_subtitles = episode.subtitles.setdefault(language.code, [])
                    if not episode_subtitles:
                        matched_episodes += 1
                    episode_subtitles.append(Subtitle(order_number, row.get("text", "")))
                    matched_rows += 1
        logger.info(
            "Extracted %d subtitle rows across %d episodes for %s",
            matched_rows,
            matched_episodes,
            language.code,
        )

    for episode in context.episodes:
        for subtitles in episode.subtitles.values():
            subtitles.sort(key=lambda subtitle: subtitle.order_number)
