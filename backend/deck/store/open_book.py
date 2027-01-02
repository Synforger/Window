"""Opening a book by its name: the declaration files say which file it is, the folder of that file and the folder of its day's
copies (`backups/`) are made, parents and all, when they are not there (a tab cannot make a folder of a boundary the
guard closes to it), the file and its copies are kept readable by their owner alone, and the tables are brought up to date. Which book a tab uses by default is the mouth's choice. Used by
those mouths.
"""
from __future__ import annotations

import logging
import stat
from pathlib import Path

from backend.deck.book_declaration import BookDeclaration
from backend.deck.rules.book_declarations import resolve_book
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.daily_backup import BACKUP_FOLDER
from backend.deck.store.deck_database import Clock, DeckDatabase, utc_now
from backend.deck.store.scale import ScaleSourceReader

logger = logging.getLogger(__name__)

# What only the owner may read: the file of a book, and the folder that holds its copies.
PRIVATE_FILE_MODE = 0o600
PRIVATE_FOLDER_MODE = 0o700
# The files SQLite keeps beside a book in use (new ones take the mode of the book's file).
SQLITE_SIDE_SUFFIXES = ("-wal", "-shm")


def open_book(book: str, *, folder: Path | None = None, clock: Clock = utc_now, scale_source: ScaleSourceReader | None = None) -> DeckDatabase:
    """Open the book `book` as the declaration files in `folder` (the declaration folder when not given) say. Raises
    `Refused(["unknown_book"])` for a name no file declares."""
    return open_declared(resolve_book(read_declarations(folder), book), clock=clock, scale_source=scale_source)


def open_declared(declaration: BookDeclaration, *, clock: Clock = utc_now, scale_source: ScaleSourceReader | None = None) -> DeckDatabase:
    """Open the book a declaration names, making the folders of its file and of its day's copies when they are not there."""
    (declaration.database_file.parent / BACKUP_FOLDER).mkdir(parents=True, exist_ok=True)
    database = DeckDatabase.open(declaration.database_file, clock=clock, scale_source=scale_source)
    _keep_private(declaration.database_file)
    database.use_company(declaration.boundary is not None)
    database.use_book_name(declaration.name)
    return database


def _keep_private(database_file: Path) -> None:
    """Take the reading of the book and of its copies from everyone but the owner. A mode that is right already is not
    written again: writing it moves the folder's change time, which the guard reads as files brought in from elsewhere and reads all the copies again.
    A mode that cannot be changed is a warning: the book opens all the same."""
    files = [database_file, *(database_file.with_name(f"{database_file.name}{suffix}") for suffix in SQLITE_SIDE_SUFFIXES)]
    try:
        _set_mode(database_file.parent / BACKUP_FOLDER, PRIVATE_FOLDER_MODE)
        for file in files:
            if file.is_file():
                _set_mode(file, PRIVATE_FILE_MODE)
    except OSError as error:
        logger.warning("deck: the mode of a book's files could not be changed (file=%s, error=%s)", database_file, type(error).__name__)


def _set_mode(path: Path, mode: int) -> None:
    if stat.S_IMODE(path.stat().st_mode) != mode:
        path.chmod(mode)
