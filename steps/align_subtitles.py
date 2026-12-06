"""Align ordered English subtitles to episode audio when an MP4 is available."""

from __future__ import annotations

import logging
import re
import shutil

from ..subtitle_context import Context, Episode, Subtitle
from . import step


logger = logging.getLogger(__name__)
WORD_PATTERN = re.compile(r"[\w']+", re.UNICODE)


@step(depends_on=("extract_subtitles",))
def align_subtitles(context: Context) -> None:
    """Use an existing English SRT or WhisperX timings, then share them by cue label."""

    jobs = [episode for episode in context.episodes if not episode.has_srt]
    if not jobs:
        logger.info("No episodes need subtitle alignment")
        return

    english = next(
        (language for language in context.languages if language.code.casefold() == "en-us"),
        next((language for language in context.languages if language.code.casefold().startswith("en-")), None),
    )
    if english is None:
        logger.warning("Found episode MP4 files but no English language TSV; skipping audio alignment")
        return

    # A previously generated English SRT is an authoritative timing source and
    # avoids needing to run forced alignment again.
    remaining_jobs = []
    for episode in jobs:
        episode_dir = context.tv_dir / episode.dir_name
        video = next(iter(sorted(episode_dir.glob("*.mp4"))), None)
        srt_path = context.tv_dir / episode.dir_name / f"{english.name}.srt"
        if episode.yaml_has_timestamps:
            if _apply_yaml_timings(episode, english.code):
                logger.info("Applied existing subtitles.yaml timings: %s", episode.dir_name)
            else:
                logger.warning("Could not match subtitles.yaml cues to English subtitles: %s", episode.dir_name)
            continue
        if srt_path.is_file() and _apply_srt_timings(episode, english.code, srt_path):
            logger.info("Applied existing English SRT timings to all languages: %s", srt_path.name)
        elif video is not None:
            remaining_jobs.append((episode, video))
        else:
            logger.info("No MP4 or timed English SRT for %s; cannot create timed subtitles", episode.dir_name)
    jobs = remaining_jobs
    if not jobs:
        return

    if shutil.which("ffmpeg") is None:
        raise RuntimeError(
            "Audio alignment requires FFmpeg to read episode audio. "
            "Install FFmpeg and add its `bin` directory to PATH, then restart the terminal."
        )

    try:
        import whisperx
    except ImportError as error:
        raise RuntimeError(
            "Audio alignment requires WhisperX. Install it with `python -m pip install whisperx`."
        ) from error

    # ROCm-enabled PyTorch exposes AMD GPUs through the same ``cuda`` API.
    # A regular CPU-only or Windows PyTorch install reports this as unavailable.
    try:
        import torch

        device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cuda":
            logger.info("WhisperX GPU: %s", torch.cuda.get_device_name(0))
        else:
            logger.info("No PyTorch GPU detected; WhisperX will use CPU")
    except ImportError:
        device = "cpu"
        logger.info("PyTorch not found; WhisperX will use CPU")

    logger.info("Loading WhisperX English forced-alignment model on %s", device)
    align_model, metadata = whisperx.load_align_model(language_code="en", device=device)

    try:
        from tqdm.auto import tqdm

        episode_jobs = tqdm(jobs, desc="WhisperX alignment", unit="episode")
    except ImportError:
        episode_jobs = jobs

    for index, (episode, video) in enumerate(episode_jobs, start=1):
        subtitles = episode.subtitles.get(english.code, [])
        if not subtitles:
            logger.warning("Skipping %s: no English subtitles to align", episode.dir_name)
            continue
        logger.info(
            "Aligning episode %d/%d (%d English cues): %s",
            index,
            len(jobs),
            len(subtitles),
            video.name,
        )
        aligned = _align_episode(whisperx, align_model, metadata, video, subtitles, device)
        if not aligned:
            logger.warning("WhisperX returned no word timings for %s", episode.dir_name)
            continue
        if not _apply_word_timings(episode, english.code, aligned):
            logger.warning("Skipping SRT output for %s: not every English cue received timings", episode.dir_name)


def _align_episode(whisperx, align_model, metadata, video, subtitles, device):
    transcript = " ".join(subtitle.text.strip() for subtitle in subtitles if subtitle.text.strip())
    if not transcript:
        return []
    audio = whisperx.load_audio(str(video))
    result = whisperx.align(
        [{"start": 0.0, "end": len(audio) / 16000, "text": transcript}],
        align_model,
        metadata,
        audio,
        device,
        return_char_alignments=False,
    )
    return [word for word in result.get("word_segments", []) if word.get("start") is not None]


def _apply_word_timings(episode: Episode, english_code: str, word_timings: list[dict]) -> bool:
    english_subtitles = episode.subtitles[english_code]
    word_index = 0
    for subtitle in english_subtitles:
        word_count = len(WORD_PATTERN.findall(subtitle.text))
        if word_count == 0:
            continue
        cue_words = word_timings[word_index : word_index + word_count]
        if len(cue_words) != word_count or any(word.get("end") is None for word in cue_words):
            break
        start = float(cue_words[0]["start"])
        end = float(cue_words[-1]["end"])
        if end - start > 5.0:
            start = max(0.0, end - 2.0)
        subtitle.start_seconds = start
        subtitle.end_seconds = end
        word_index += len(cue_words)

    if any(
        subtitle.text.strip() and (subtitle.start_seconds is None or subtitle.end_seconds is None)
        for subtitle in english_subtitles
    ):
        return False

    # Translate subtitle rows by their shared numeric order, even when a language
    # omits a cue. This avoids assigning a neighboring cue's timing by list index.
    timings = {
        subtitle.order_number: (subtitle.start_seconds, subtitle.end_seconds)
        for subtitle in english_subtitles
    }
    for language_subtitles in episode.subtitles.values():
        if language_subtitles is english_subtitles:
            continue
        for subtitle in language_subtitles:
            start, end = timings.get(subtitle.order_number, (None, None))
            subtitle.start_seconds = start
            subtitle.end_seconds = end
    return True


def _apply_srt_timings(episode: Episode, english_code: str, srt_path) -> bool:
    """Apply existing SRT timings to matching English cue labels and translations."""
    english_subtitles = episode.subtitles.get(english_code, [])
    if not english_subtitles:
        return False
    entries = []
    blocks = srt_path.read_text(encoding="utf-8-sig").strip().split("\n\n")
    for block in blocks:
        lines = block.splitlines()
        if len(lines) < 3 or " --> " not in lines[1]:
            continue
        start, end = lines[1].split(" --> ", 1)
        entries.append((start, end, " ".join(lines[2:]).strip()))

    entry_index = 0
    for subtitle in english_subtitles:
        if not subtitle.text.strip() or entry_index >= len(entries):
            continue
        start, end, text = entries[entry_index]
        if " ".join(subtitle.text.split()) != " ".join(text.split()):
            # Some source rows may have no timed cue in the existing SRT.
            continue
        subtitle.start_seconds = _parse_timestamp(start)
        subtitle.end_seconds = _parse_timestamp(end)
        entry_index += 1
    if entry_index != len(entries):
        logger.warning("Existing SRT text does not match English cue order in %s", srt_path)
        return False

    timings = {
        subtitle.order_number: (subtitle.start_seconds, subtitle.end_seconds)
        for subtitle in english_subtitles
    }
    for language_subtitles in episode.subtitles.values():
        if language_subtitles is english_subtitles:
            continue
        for subtitle in language_subtitles:
            subtitle.start_seconds, subtitle.end_seconds = timings.get(
                subtitle.order_number, (None, None)
            )
    return True


def _apply_yaml_timings(episode: Episode, english_code: str) -> bool:
    """Apply existing YAML cue timings to matching English cues and translations."""
    english_subtitles = episode.subtitles.get(english_code, [])
    if not english_subtitles:
        return False
    yaml_cues = [cue for cue in episode.yaml_cues if cue[0] and cue[1]]
    cue_index = 0
    for subtitle in english_subtitles:
        if not subtitle.text.strip() or cue_index >= len(yaml_cues):
            continue
        start, end, text = yaml_cues[cue_index]
        if text and " ".join(subtitle.text.split()) != " ".join(text.split()):
            continue
        subtitle.start_seconds = _parse_timestamp(start)
        subtitle.end_seconds = _parse_timestamp(end)
        cue_index += 1
    if cue_index != len(yaml_cues):
        return False
    timings = {
        subtitle.order_number: (subtitle.start_seconds, subtitle.end_seconds)
        for subtitle in english_subtitles
    }
    for subtitles in episode.subtitles.values():
        if subtitles is english_subtitles:
            continue
        for subtitle in subtitles:
            subtitle.start_seconds, subtitle.end_seconds = timings.get(
                subtitle.order_number, (None, None)
            )
    return True


def _parse_timestamp(timestamp: str) -> float:
    hours, minutes, remainder = timestamp.split(":")
    seconds, milliseconds = remainder.replace(",", ".").split(".")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(milliseconds) / 1000
