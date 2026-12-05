"""Upload episode SRT files to YouTube videos listed in ``upload.url``."""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, time, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..subtitle_context import Context
from . import step


logger = logging.getLogger(__name__)
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*]')
VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]


@step(depends_on=("write_subtitles_smi",))
def upload_subtitles(context: Context) -> None:
    """Upload subtitles, stopping cleanly if the YouTube quota is exhausted."""
    try:
        _upload_subtitles(context)
    except Exception as error:
        if not _is_quota_exceeded(error):
            raise
        logger.info("Stopping YouTube subtitle uploads: daily API quota is exhausted")


def _upload_subtitles(context: Context) -> None:
    """Upload SRT files for each episode with an ``upload.url`` file."""
    upload_jobs = []
    for episode in context.episodes:
        episode_dir = context.tv_dir / episode.dir_name
        url_file = episode_dir / "upload.url"
        if not url_file.is_file():
            continue
        video_id = _video_id(url_file.read_text(encoding="utf-8-sig").strip())
        srt_files = sorted(episode_dir.glob("*.srt"), key=lambda path: path.name.casefold())
        if not srt_files:
            logger.warning("Skipping YouTube upload for %s: no SRT files", episode.dir_name)
            continue
        upload_jobs.extend((episode.episode_name, video_id, path) for path in srt_files)

    if not upload_jobs:
        logger.info("No episodes with upload.url files and SRT subtitles")
        return

    youtube = _youtube_client(context)
    # YouTube has no API for reading the remaining project quota. This lightweight
    # request detects a quota that is already exhausted before caption uploads.
    try:
        _execute_youtube_request(
            youtube.channels().list(part="id", mine=True),
            "checking YouTube API quota before uploads",
        )
    except Exception as error:
        if not _is_quota_exceeded(error):
            raise
        logger.info("Skipping YouTube subtitle uploads because the daily API quota is exhausted")
        return

    uploaded = 0
    skipped = 0
    tracks_by_video = {}
    for episode_name, video_id, srt_path in upload_jobs:
        language = _language_for_srt(context, srt_path)
        if language is None:
            logger.warning("Skipping %s: no language matches SRT filename", srt_path.name)
            skipped += 1
            continue

        if video_id not in tracks_by_video:
            tracks_by_video[video_id] = _execute_youtube_request(youtube.captions().list(
                part="snippet", videoId=video_id
            ), f"listing caption tracks for {episode_name}").get("items", [])
        existing = tracks_by_video[video_id]
        language_code = language.code.replace("_", "-").casefold()
        if any(
            item.get("snippet", {}).get("language", "").replace("_", "-").casefold()
            == language_code
            and item.get("snippet", {}).get("trackKind", "standard").upper() != "ASR"
            for item in existing
        ):
            logger.info("Skipping %s for %s: track already exists", language.name, episode_name)
            skipped += 1
            continue

        from googleapiclient.http import MediaFileUpload

        _execute_youtube_request(youtube.captions().insert(
            part="snippet",
            body={
                "snippet": {
                    "videoId": video_id,
                    "language": language.code,
                    "name": _track_name(language),
                    "isDraft": False,
                }
            },
            media_body=MediaFileUpload(str(srt_path), mimetype="text/plain", resumable=True),
        ), f"uploading {language.name} captions for {episode_name}")
        tracks_by_video[video_id].append({"snippet": {"language": language.code}})
        uploaded += 1
        logger.info("Uploaded %s to %s", language.name, episode_name)

    logger.info("YouTube subtitle upload complete: %d uploaded, %d skipped", uploaded, skipped)


def _execute_youtube_request(request, action: str):
    """Execute a YouTube API request and explain when daily quota resets."""
    try:
        return request.execute()
    except Exception as error:
        try:
            from googleapiclient.errors import HttpError
        except ImportError:
            raise
        if not isinstance(error, HttpError):
            raise

        reasons = {
            detail.get("reason")
            for detail in getattr(error, "error_details", [])
            if isinstance(detail, dict)
        }
        if "quotaExceeded" in reasons:
            try:
                pacific = ZoneInfo("America/Los_Angeles")
                riga = ZoneInfo("Europe/Riga")
                now = datetime.now(pacific)
                reset = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=pacific)
                reset_text = reset.astimezone(riga).strftime("%Y-%m-%d %H:%M %Z")
            except ZoneInfoNotFoundError:
                reset_text = "midnight Pacific Time (America/Los_Angeles); convert to Riga time (Europe/Riga)"
            logger.info(
                "YouTube API quota exceeded while %s. The daily quota resets at %s.",
                action,
                reset_text,
            )
        raise


def _is_quota_exceeded(error: Exception) -> bool:
    """Return whether a YouTube API error reports exhausted daily quota."""
    try:
        from googleapiclient.errors import HttpError
    except ImportError:
        return False
    if not isinstance(error, HttpError):
        return False
    return any(
        detail.get("reason") == "quotaExceeded"
        for detail in getattr(error, "error_details", [])
        if isinstance(detail, dict)
    )


def _video_id(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.casefold().removeprefix("www.")
    if host == "youtu.be":
        candidate = parsed.path.strip("/").split("/", 1)[0]
    elif host in {"youtube.com", "m.youtube.com", "music.youtube.com"}:
        candidate = parse_qs(parsed.query).get("v", [""])[0]
        if not candidate:
            parts = parsed.path.strip("/").split("/")
            candidate = parts[1] if len(parts) > 1 and parts[0] in {"shorts", "embed", "live"} else ""
    else:
        candidate = ""
    if not VIDEO_ID_PATTERN.fullmatch(candidate):
        raise ValueError(f"Invalid YouTube video URL in upload.url: {url}")
    return candidate


def _language_for_srt(context: Context, srt_path: Path):
    for language in context.languages:
        safe_name = INVALID_FILENAME_CHARS.sub("_", language.name).strip(" .")
        if srt_path.stem.casefold() == safe_name.casefold():
            return language
    return None


def _track_name(language) -> str:
    """Use concise names, retaining region labels for Chinese and Spanish."""
    code = language.code.replace("_", "-").casefold()
    regional_names = {
        "zh-cn": "Chinese (Simplified)",
        "zh-tw": "Chinese (Traditional)",
        "es-es": "Spanish (Spain)",
        "es-mx": "Spanish (Mexico)",
    }
    if code in regional_names:
        return regional_names[code]
    return language.name.split("(", 1)[0].strip()


def _youtube_client(context: Context):
    try:
        from dotenv import load_dotenv
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as error:
        raise RuntimeError(
            "YouTube subtitle upload requires google-api-python-client, google-auth-oauthlib, "
            "google-auth, and python-dotenv. Install them with `python -m pip install "
            "google-api-python-client google-auth-oauthlib google-auth python-dotenv`."
        ) from error

    env_file = context.script_dir / ".env"
    load_dotenv(env_file)

    def configured_path(variable: str, default: Path) -> Path:
        value = os.environ.get(variable)
        path = Path(value).expanduser() if value else default
        if not path.is_absolute():
            path = env_file.parent / path
        return path.resolve()

    client_secrets = configured_path(
        "YOUTUBE_CLIENT_SECRETS", context.script_dir / "client_secret.json"
    )
    token_file = configured_path(
        "YOUTUBE_TOKEN_FILE",
        Path.home() / ".config" / "gta-subtitles" / "youtube-token.json",
    )
    if not client_secrets.is_file():
        raise FileNotFoundError(
            "YouTube OAuth client file not found. Set YOUTUBE_CLIENT_SECRETS to a Google OAuth "
            "Desktop app client_secret.json file."
        )

    credentials = Credentials.from_authorized_user_file(str(token_file), SCOPES) if token_file.is_file() else None
    if not credentials or not credentials.valid:
        if credentials and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        else:
            credentials = InstalledAppFlow.from_client_secrets_file(
                str(client_secrets), SCOPES
            ).run_local_server(port=0)
        token_file.parent.mkdir(parents=True, exist_ok=True)
        token_file.write_text(credentials.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=credentials)
