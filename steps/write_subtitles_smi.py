"""Generate one SAMI subtitle file per language from episode YAML."""

from __future__ import annotations

import html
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
TEXT_MARKUP_PATTERN = re.compile(
    r"(~n~|~m~|~s~|~t~|~COLOR_SUBTITLE_FOREIGN_DIALOGUE~)", re.IGNORECASE
)


@step(depends_on=("write_subtitles_yaml",))
def write_subtitles_smi(context: Context) -> None:
    """Generate ``en-US.smi`` and language-coded SMI files from subtitles.yaml."""

    written = 0
    for episode in context.episodes:
        episode_dir = context.tv_dir / episode.dir_name
        yaml_path = episode_dir / "subtitles.yaml"
        if not yaml_path.is_file():
            continue

        cues = _read_yaml_cues(yaml_path.read_text(encoding="utf-8-sig"))
        language_codes = {"en-US"}
        language_codes.update(
            key
            for cue in cues
            for key, value in cue.items()
            if value and LANGUAGE_CODE_PATTERN.fullmatch(key)
        )
        for language_code in sorted(language_codes, key=str.casefold):
            entries = []
            for cue in cues:
                text = cue.get("text") if language_code == "en-US" else cue.get(language_code)
                if not text:
                    continue
                start = _timestamp_milliseconds(cue.get("start"))
                end = _timestamp_milliseconds(cue.get("end"))
                if start is None or end is None or end <= start:
                    logger.warning(
                        "Skipping untimed or invalid cue in %s for %s",
                        yaml_path,
                        language_code,
                    )
                    continue
                entries.append((start, end, _format_text(text)))

            if not entries:
                continue
            output_path = episode_dir / f"{language_code}.smi"
            output_path.write_text(_format_smi(language_code, entries), encoding="utf-8")
            written += 1
            logger.info("Wrote %s (%d cues)", output_path, len(entries))

    logger.info("Wrote %d SMI subtitle files", written)


def _read_yaml_cues(contents: str) -> list[dict[str, str]]:
    cues = []
    current: dict[str, str] | None = None
    for line in contents.splitlines():
        if line.startswith("- "):
            if current is not None:
                cues.append(current)
            current = {}
            line = line[2:]
        if current is None or ":" not in line:
            continue
        key, value = line.strip().split(":", 1)
        value = value.strip()
        if value.startswith('"'):
            parsed = json.loads(value)
            if isinstance(parsed, str):
                current[key] = parsed
        elif value and value.casefold() not in {"null", "~"}:
            current[key] = value
    if current is not None:
        cues.append(current)
    return cues


def _timestamp_milliseconds(timestamp: str | None) -> int | None:
    if timestamp is None:
        return None
    match = TIMESTAMP_PATTERN.fullmatch(timestamp)
    if match is None:
        return None
    return (
        int(match["hours"]) * 3_600_000
        + int(match["minutes"]) * 60_000
        + int(match["seconds"]) * 1_000
        + int(match["milliseconds"])
    )


def _format_text(text: str) -> str:
    """Convert GTA newline and gray-line markers into escaped HTML."""
    lines: list[str] = []
    rendered: list[str] = []
    current = ""
    current_color: str | None = None
    current_is_gray = False
    pending_gray = False
    at_line_start = True

    for token in TEXT_MARKUP_PATTERN.split(text):
        marker = token.casefold()
        if marker == "~n~":
            _append_segment(rendered, current, current_color, current_is_gray)
            lines.append("".join(rendered))
            rendered = []
            current = ""
            current_color = None
            current_is_gray = pending_gray
            pending_gray = False
            at_line_start = True
        elif marker == "~m~":
            if at_line_start:
                current_is_gray = True
            else:
                pending_gray = True
        elif marker in {"~t~", "~color_subtitle_foreign_dialogue~"}:
            _append_segment(rendered, current, current_color, current_is_gray)
            current = ""
            current_color = Context.T_COLOR
            if at_line_start:
                current_is_gray = False
        elif marker == "~s~":
            _append_segment(rendered, current, current_color, current_is_gray)
            current = ""
            current_color = None
        else:
            current += token
            if token:
                at_line_start = False

    _append_segment(rendered, current, current_color, current_is_gray)
    lines.append("".join(rendered))
    return "<br>".join(lines)


def _append_segment(
    rendered: list[str], text: str, color: str | None, is_gray: bool
) -> None:
    if text:
        gray_color = Context.M_COLOR if color is None and is_gray else None
        rendered.append(_format_line(text, color, gray_color))


def _format_line(text: str, color: str | None = None, gray_color: str | None = None) -> str:
    escaped = html.escape(text, quote=False)
    if color is not None:
        return f'<b><font color="{color}">{escaped}</font></b>'
    if gray_color is not None:
        return f'<font color="{gray_color}">{escaped}</font>'
    return escaped


def _format_smi(language_code: str, entries: list[tuple[int, int, str]]) -> str:
    change_times = sorted({time for start, end, _ in entries for time in (start, end)})
    body = []
    previous_text = None
    for timestamp in change_times:
        active = [entry for entry in entries if entry[0] <= timestamp < entry[1]]
        text = active[-1][2] if active else "&nbsp;"
        if text == previous_text:
            continue
        body.append(f'<SYNC Start={timestamp}><P Class="{language_code}">{text}</P></SYNC>')
        previous_text = text

    return (
        '<SAMI>\n'
        '<HEAD>\n'
        '<META http-equiv="Content-Type" content="text/html; charset=utf-8">\n'
        '<STYLE TYPE="text/css">\n'
        '<!--\n'
        'P { margin-left: 2%; margin-right: 2%; }\n'
        f'.{language_code} {{ Name: {language_code}; lang: {language_code}; SAMIType: CC; }}\n'
        '-->\n'
        '</STYLE>\n'
        '</HEAD>\n'
        '<BODY>\n'
        + "\n".join(body)
        + '\n</BODY>\n'
        '</SAMI>\n'
    )
