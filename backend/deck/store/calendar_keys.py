"""The key files of the calendars of each book, from the client's configuration: `deck_calendars` is an object with a row for
each book, `{"<book>": {"credentials_file": "<path>", "write_credentials_file": "<path>"}}`, each a key file in Google's
OAuth form, as the `default` of `calendar`: the first reads the calendars (scope `calendar.readonly`), the second writes the
primary calendar of the same login (scope `calendar.events`). A book with no first one has no calendar to read, and a book
with no second one cannot be written. A value that cannot be used is left out. Used by `calendar_loop.py`,
`calendar_door.py` and `routes/deck_operator_calendar.py`.
"""
from __future__ import annotations

from pathlib import Path

from backend._common import config as _config

CONFIG_KEY = "deck_calendars"
KEY_FIELD = "credentials_file"
WRITE_KEY_FIELD = "write_credentials_file"


def key_files() -> dict[str, Path]:
    """The key file that reads the calendars of each book that has one, by the book's name."""
    return _files_of(KEY_FIELD)


def key_file_of(book: str) -> Path | None:
    """The key file that reads the calendars of `book`; None when it has none."""
    return key_files().get(book)


def write_key_file_of(book: str) -> Path | None:
    """The key file that writes the calendar of `book`; None when it has none."""
    return _files_of(WRITE_KEY_FIELD).get(book)


def _files_of(field: str) -> dict[str, Path]:
    raw = _config.get_config().get(CONFIG_KEY)
    if not isinstance(raw, dict):
        return {}
    return {book: Path(row[field]).expanduser() for book, row in raw.items()
            if isinstance(row, dict) and isinstance(row.get(field), str) and row[field]}
