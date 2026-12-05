"""Discover episode folders under the TV directory."""

import logging

from ..subtitle_context import Context, Episode

from . import step


logger = logging.getLogger(__name__)


@step(depends_on=())
def get_episodes(context: Context) -> None:
    """Store episode folders and mark those with more than one SRT file."""

    context.episodes = [
        Episode(name=folder.name, has_srt=sum(1 for _ in folder.glob("*.srt")) > 1)
        for folder in sorted(context.tv_dir.iterdir(), key=lambda path: path.name.casefold())
        if folder.is_dir()
    ]
    logger.info("Found %d episode folders in %s", len(context.episodes), context.tv_dir)
