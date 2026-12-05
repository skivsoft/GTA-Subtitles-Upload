"""Run the subtitle preparation pipeline."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from .steps.extract_subtitles import extract_subtitles
from .steps.get_episodes import get_episodes
from .steps.get_languages import get_languages
from .steps.align_subtitles import align_subtitles
from .steps.write_srt_files import write_srt_files
from .steps.upload_subtitles import upload_subtitles
from .subtitle_context import Context


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

Step = Callable[[Context], None]
PIPELINE: tuple[Step, ...] = (
    get_episodes,
    get_languages,
    extract_subtitles,
    align_subtitles,
    write_srt_files,
    upload_subtitles,
)


def run_pipeline(context: Context, steps: Iterable[Step]) -> Context:
    """Run each step in order, allowing steps to update shared context."""

    ordered_steps = tuple(steps)
    total_steps = len(ordered_steps)
    for step_number, step in enumerate(ordered_steps, start=1):
        print(f"[Step {step_number} of {total_steps}]: {step.__name__}")
        step(context)
    return context


def main() -> None:
    context = run_pipeline(Context(), PIPELINE)
    logger.info(
        "Subtitle preparation complete: %d episodes, %d languages",
        len(context.episodes),
        len(context.languages),
    )


if __name__ == "__main__":
    main()
