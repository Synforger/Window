"""Which account each answer on this machine is counted for, and in which conversation record: the one rule every count
of use by account goes through. An answer is counted for the account its conversation was on when it was given, told in
this order:

1. the usage-window log: the row of the conversation nearest in time (`answer_home.logged_account`);
2. the login the record it was first written into notes for it (`record_logins.py`), for an answer the log has no row
   near (a log that was rotated away, a conversation without a status line);
3. the records folder, where only one login writes into it (`answer_home.told_by_folder`).

An answer none of these tells is counted for no account. For a caller that asks about the same answers again and again,
what was told for an answer old enough to stay is kept (`settled_accounts.py`) and told again only when what it was told
from is another. Reads the configuration, the clock, the records, the log and the logins.
Used by `account_cost.py` (the sums of one account), `deck/doors/spent_count.py` (what a row used),
`child_watch/usage_sensors.py` and `tickets/ticket_tally_line.py`.
"""
from __future__ import annotations

import glob
import os
import time
from collections import defaultdict
from collections.abc import Hashable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, Protocol

from backend._common import config as _config
from backend.usage.answer_home import ROW_REACH_SEC, LogRows, Record, logged_account, original_of, told_by_folder
from backend.usage.login_marks import read_login_marks
from backend.usage.record_logins import RecordLogins
from backend.usage.settled_accounts import SettledAccounts, Told
from backend.usage.usage_log_sessions import UsageLogSessions

RECORD_SUFFIX = ".jsonl"
#: An answer older than this is told from rows of the log that are all written: a row says the account of an answer no
#: further than `ROW_REACH_SEC` from it (x 2)
SETTLED_AFTER_SEC = 2 * ROW_REACH_SEC

#: What was read of each record for its logins, and of each usage-window log, kept so that a file is read once
_record_logins: dict[str, RecordLogins] = {}
_usage_logs: dict[str, UsageLogSessions] = {}


class Copy(Protocol):
    """One answer as a record holds it. `producer` is the session that made it: the row's `session_id`, which a copy
    keeps (the `sessionId` beside it is rewritten to the copy's own). "" in a row without it."""

    @property
    def message_id(self) -> str: ...

    @property
    def at(self) -> float: ...

    @property
    def producer(self) -> str: ...


class Held(NamedTuple):
    """An answer and the record it was read from."""

    path: Path
    message_id: str
    at: float
    producer: str


class Counted(NamedTuple):
    """An answer as it is counted: the record it is counted in, one copy of it and the accounts it is counted for. One
    account as a rule; more than one where they cannot be told apart (one login); none where nothing tells."""

    record: Record
    copy: Copy
    accounts: tuple[str, ...]


def records_since(since: float) -> list[Record]:
    """The records of every account written to at `since` or later, each file once however many paths lead to it."""
    paths = sorted((path, str(folder)) for folder in _config.CLAUDE_PROJECTS_DIRS
                   for path in glob.glob(os.path.join(glob.escape(str(folder)), "*", "*" + RECORD_SUFFIX)))
    records: list[Record] = []
    seen: set[str] = set()
    for path, folder in paths:
        status = _status(path)
        if status is None or status.st_mtime < since:
            continue
        # Resolved only for a record written in time: it costs more than all the rest of the listing
        real = os.path.realpath(path)
        if real in seen:
            continue
        seen.add(real)
        records.append(_record(path, folder, status))
    return records


def counted_answers(held: Mapping[Record, Sequence[Copy]],
                    settled: SettledAccounts | None = None) -> dict[Hashable, Counted]:
    """Every answer `held` holds, once however many records hold a copy of it, by `answer_key`. `settled` keeps what was
    told for a caller that asks about the same answers again and again; without it every answer is told anew."""
    # Nothing is made per answer that one record holds: a caller asks about tens of thousands at once
    first_holder: dict[Hashable, Record] = {}
    holders: dict[Hashable, list[Record]] = {}
    copies: dict[Hashable, Copy] = {}
    for record, answers in held.items():
        path = record.path
        for answer in answers:
            key = answer.message_id or answer_key(path, answer)
            if key in copies:
                holders.setdefault(key, [first_holder[key]]).append(record)
            else:
                first_holder[key], copies[key] = record, answer
    marks = read_login_marks(_config.ACCOUNTS)
    writers = _writers_by_folder()
    log = _usage_log()
    notes: dict[str, tuple[int, Mapping[str, str | None]]] = {}
    if settled is not None:
        settled.rebase((tuple(marks.items()), tuple((folder, tuple(names)) for folder, names in writers.items()),
                        (_config.RATE_LIMITS_LOG_PATH, log.reading()) if log else None))
    counted: dict[Hashable, Counted | None] = {}
    untold: list[tuple[Hashable, Copy, Record, list[Record], tuple[str, ...] | None]] = []
    for key, copy in copies.items():
        records = holders.get(key)
        if records is None:
            original, paths = first_holder[key], None
        else:
            original = original_of(records, copy.producer)
            paths = tuple(record.path for record in records) if settled is not None else None
        told = settled.get(key) if settled is not None else None
        if (told is not None and told.counted.copy is copy and told.holders == paths
                and told.counted.record.path == original.path
                and (told.noted is None or _notes(told.noted[0], notes)[0] == told.noted[1])):
            found = told.counted
            # The path is the same, so only when it was made can differ (on a system that does not keep that)
            counted[key] = found if found.record.born == original.born else found._replace(record=original)
        else:
            counted[key] = None
            untold.append((key, copy, original, records or [original], paths))
    sessions = {session for _key, copy, _original, records, _paths in untold
                for session in (copy.producer, *(record.session for record in records))}
    rows = log.load(sessions - {""}) if log and untold else {}
    now = time.time()
    for key, copy, original, records, paths in untold:
        accounts, noted, stays = _accounts_of_one(copy, original, records, rows, marks, writers, notes)
        counted[key] = found = Counted(original, copy, accounts)
        if settled is not None and stays and now - copy.at > SETTLED_AFTER_SEC:
            settled.add(key, Told(found, paths, noted))
    return counted


def answer_key(path: str, answer: Copy) -> Hashable:
    """What names an answer: its id. Answers without an id cannot be told to be one, so each stays with its record."""
    return answer.message_id or (path, answer.at)


def accounts_of(answers: Sequence[Held]) -> list[tuple[str, ...]]:
    """For each of `answers`, the accounts it is counted for (`Counted.accounts`).

    The other holders of an answer are looked for under the record names of its producer and of the record it was read
    from, in every account's folder: a tab that moved to another account and a fork leave a copy there.
    """
    names = _folder_names()
    read = {path: _record(str(path), names.get(_config.entity_key(path.parent.parent), ""), status)
            for path in {answer.path for answer in answers} if (status := _status(str(path))) is not None}
    held: dict[Record, list[Held]] = defaultdict(list)
    for answer in answers:
        if (record := read.get(answer.path)) is not None:
            held[record].append(answer)
    if len(names) > 1 or any(answer.producer not in ("", answer.path.stem) for answer in answers):
        _add_other_holders(held, answers, names)
    counted = counted_answers(held)
    return [found.accounts if (found := counted.get(answer_key(str(answer.path), answer))) is not None else ()
            for answer in answers]


def _accounts_of_one(copy: Copy, original: Record, holders: Sequence[Record], rows: LogRows,
                     marks: Mapping[str, str | None], writers: Mapping[str, list[str]],
                     notes: dict[str, tuple[int, Mapping[str, str | None]]],
                     ) -> tuple[tuple[str, ...], tuple[str, int] | None, bool]:
    """The accounts of one answer, by the order the module tells → them, the record whose login notes were asked with
    their revision (None when the log told), and whether they may be kept: not when those notes do not hold the answer
    yet. `notes` keeps what the records read so far note."""
    sessions = {copy.producer, *(record.session for record in holders)}
    logged = logged_account(rows, sessions, copy.at)
    if logged in marks:
        return (logged,), None, True
    noted, stays = None, True
    if copy.message_id:
        revision, logins = _notes(original.path, notes)
        noted, stays = (original.path, revision), copy.message_id in logins
        mark = logins.get(copy.message_id)
        if mark is not None and (matching := tuple(account for account, theirs in marks.items() if theirs == mark)):
            return matching, noted, stays
    return told_by_folder(writers.get(original.folder, []), marks), noted, stays


def _notes(path: str, notes: dict[str, tuple[int, Mapping[str, str | None]]]) -> tuple[int, Mapping[str, str | None]]:
    """`RecordLogins.load_revised` of the record at `path`, read once for `notes`."""
    if path not in notes:
        notes[path] = _record_logins.setdefault(path, RecordLogins(path)).load_revised()
    return notes[path]


def _usage_log() -> UsageLogSessions | None:
    path = _config.RATE_LIMITS_LOG_PATH
    if not path:
        return None
    return _usage_logs.setdefault(path, UsageLogSessions(path))


def _writers_by_folder() -> dict[str, list[str]]:
    """Each records folder → the accounts of the configuration that write into it. One name for each folder, so that
    accounts whose folders are one folder through a link read as one."""
    names = _folder_names()
    writers: dict[str, list[str]] = defaultdict(list)
    for account in _config.ACCOUNTS:
        if folder := names.get(_config.entity_key(_config.projects_dir_for_account(account))):
            writers[folder].append(account)
    return writers


def _add_other_holders(held: dict[Record, list[Held]], answers: Sequence[Held], names: Mapping[object, str]) -> None:
    """Add to `held` the records named after a producer or a record of `answers` that hold copies of some of them."""
    wanted = {answer.message_id: answer for answer in answers if answer.message_id}
    sessions = {answer.producer for answer in answers if answer.producer} | {record.session for record in held}
    known = {os.path.realpath(record.path) for record in held}
    for folder in names.values():
        for session in sorted(sessions):
            pattern = os.path.join(glob.escape(folder), "*", glob.escape(session) + RECORD_SUFFIX)
            for path in glob.glob(pattern):
                if os.path.realpath(path) in known or (status := _status(path)) is None:
                    continue
                known.add(os.path.realpath(path))
                ids = _record_logins.setdefault(path, RecordLogins(path)).load()
                if copies := [wanted[key] for key in ids.keys() & wanted.keys()]:
                    held[_record(path, folder, status)] = copies


def _folder_names() -> dict[object, str]:
    return {_config.entity_key(listed): str(listed) for listed in _config.CLAUDE_PROJECTS_DIRS}


def _status(path: str) -> os.stat_result | None:
    try:
        return os.stat(path)
    except OSError:
        return None


def _record(path: str, folder: str, status: os.stat_result) -> Record:
    # Where the system does not keep when a file was made, the last write stands in for it
    born = getattr(status, "st_birthtime", status.st_mtime)
    return Record(path, os.path.basename(path).removesuffix(RECORD_SUFFIX), folder, born)
