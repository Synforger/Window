"""Which account each answer on this machine is counted for, and in which conversation record: the one rule every count
of use by account goes through. An answer is counted for the account its conversation was on when it was given, told in
this order:

1. the usage-window log: the row of the conversation nearest in time (`answer_home.logged_account`);
2. the login the record it was first written into notes for it (`record_logins.py`), for an answer the log has no row
   near (a log that was rotated away, a conversation without a status line);
3. the records folder, where only one login writes into it (`answer_home.told_by_folder`).

An answer none of these tells is counted for no account. Reads the configuration, the records, the log and the logins.
Used by `account_cost.py` (the sums of one account), `deck/doors/spent_count.py` (what a row used),
`child_watch/usage_sensors.py` and `tickets/ticket_tally_line.py`.
"""
from __future__ import annotations

import glob
import os
from collections import defaultdict
from collections.abc import Hashable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, Protocol

from backend._common import config as _config
from backend.usage.answer_home import LogRows, Record, logged_account, original_of, told_by_folder
from backend.usage.login_marks import read_login_marks
from backend.usage.record_logins import RecordLogins
from backend.usage.usage_log_sessions import UsageLogSessions

RECORD_SUFFIX = ".jsonl"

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
        real = os.path.realpath(path)
        if real in seen:
            continue
        status = _status(path)
        if status is None or status.st_mtime < since:
            continue
        seen.add(real)
        records.append(_record(path, folder, status))
    return records


def counted_answers(held: Mapping[Record, Sequence[Copy]]) -> dict[Hashable, Counted]:
    """Every answer `held` holds, once however many records hold a copy of it, by `answer_key`."""
    holders: dict[Hashable, list[Record]] = defaultdict(list)
    copies: dict[Hashable, Copy] = {}
    for record, answers in held.items():
        for answer in answers:
            key = answer_key(record.path, answer)
            holders[key].append(record)
            copies.setdefault(key, answer)
    sessions = {record.session for record in held} | {copy.producer for copy in copies.values()}
    rows = _usage_log_rows(sessions - {""})
    marks = read_login_marks(_config.ACCOUNTS)
    writers = _writers_by_folder()
    logins: dict[str, Mapping[str, str | None]] = {}
    counted: dict[Hashable, Counted] = {}
    for key, records in holders.items():
        copy = copies[key]
        original = original_of(records, copy.producer)
        accounts = _accounts_of_one(copy, original, records, rows, marks, writers, logins)
        counted[key] = Counted(original, copy, accounts)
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
                     logins: dict[str, Mapping[str, str | None]]) -> tuple[str, ...]:
    """The accounts of one answer, by the order the module tells. `logins` keeps what the records read so far note."""
    sessions = {copy.producer, *(record.session for record in holders)}
    logged = logged_account(rows, sessions, copy.at)
    if logged in marks:
        return (logged,)
    if copy.message_id:
        if original.path not in logins:
            logins[original.path] = _record_logins.setdefault(original.path, RecordLogins(original.path)).load()
        mark = logins[original.path].get(copy.message_id)
        if mark is not None and (noted := tuple(account for account, theirs in marks.items() if theirs == mark)):
            return noted
    return told_by_folder(writers.get(original.folder, []), marks)


def _usage_log_rows(sessions: set[str]) -> LogRows:
    path = _config.RATE_LIMITS_LOG_PATH
    if not path:
        return {}
    return _usage_logs.setdefault(path, UsageLogSessions(path)).load(sessions)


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
