"""Discover episode folders under the TV directory."""

import logging
import re

from ..subtitle_context import Context, Episode

from . import step


logger = logging.getLogger(__name__)
EPISODE_FOLDER_PATTERN = re.compile(r"^(?P<episode_name>.+)-(?P<table_id>\d+)$")


@step(depends_on=())
def get_episodes(context: Context) -> None:
    """Store episode folders and mark those with more than one SRT file."""

    context.episodes = []
    for folder in sorted(context.tv_dir.iterdir(), key=lambda path: path.name.casefold()):
        if not folder.is_dir():
            continue
        match = EPISODE_FOLDER_PATTERN.fullmatch(folder.name)
        context.episodes.append(
            Episode(
                dir_name=folder.name,
                episode_name=match.group("episode_name") if match else folder.name,
                table_id=match.group("table_id") if match else None,
                has_srt=sum(1 for _ in folder.glob("*.srt")) > 1,
            )
        )
    logger.info("Found %d episode folders in %s", len(context.episodes), context.tv_dir)
