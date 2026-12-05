"""Discover language TSV files in the localization directory."""

import re
import logging
import csv

from ..subtitle_context import Context, Language
from . import step


LANGUAGE_FILE_PATTERN = re.compile(r"^[a-z]{2}-[A-Z]{2}\.tsv$")
logger = logging.getLogger(__name__)


@step(depends_on=())
def get_languages(context: Context) -> None:
    """Store each available ``aa-BB.tsv`` language file in context."""

    language_names: dict[str, str] = {}
    names_path = context.text_dir / "languages.tsv"
    if names_path.is_file():
        with names_path.open("r", encoding="utf-8-sig", newline="") as names_file:
            language_names = {
                row["code"]: row["language"]
                for row in csv.DictReader(names_file, delimiter="\t")
                if row.get("code") and row.get("language")
            }

    context.languages = [
        Language(code=path.stem, path=path, name=language_names.get(path.stem, path.stem))
        for path in sorted(context.text_dir.iterdir(), key=lambda item: item.name.casefold())
        if path.is_file() and LANGUAGE_FILE_PATTERN.fullmatch(path.name)
    ]
    logger.info(
        "Found %d language TSV files: %s",
        len(context.languages),
        ", ".join(f"{language.name} ({language.code})" for language in context.languages),
    )
