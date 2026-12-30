"""Which conversation record, and so which account, each answer on this machine is counted in: the records under the
folder of every account, the copies an answer has in more than one of them and the usage-window log that says where the
session was (`answer_home.counted_in` judges). Reads the configuration, the records and the log. Used by
`account_cost.py` (the sums of one account) and `deck/doors/spent_count.py` (what a row used, by account).
"""
from __future__ import annotations

import glob
import json
import logging
import os
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import NamedTuple, Protocol

from backend._common import config as _config
from backend.usage.answer_home import Record, counted_in

logger = logging.getLogger(__name__)

RECORD_SUFFIX = ".jsonl"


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


def account_folders() -> dict[str, str]:
    """The records folder of each account of the configuration. One name for each folder, so that accounts whose folders
    are one folder through a link read as one; "" for an account whose folder is not there."""
    names = _folder_names()
    return {account: names.get(_config.entity_key(_config.projects_dir_for_account(account)), "")
            for account in _config.ACCOUNTS}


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


def counted_records(held: Mapping[Record, Sequence[Copy]], folder_of: Mapping[str, str]) -> dict[str, Record]:
    """The id of every answer that two records or more hold → the record it is counted in."""
    holders: dict[str, list[Record]] = defaultdict(list)
    copies: dict[str, Copy] = {}
    for record, answers in held.items():
        for answer in answers:
            # Answers without an id cannot be told to be one, so each stays with its record
            if answer.message_id:
                holders[answer.message_id].append(record)
                copies[answer.message_id] = answer
    shared = {key: records for key, records in holders.items() if len(records) > 1}
    if not shared:
        return {}
    sessions = {record.session for records in shared.values() for record in records}
    places = _load_places(sessions | {copies[key].producer for key in shared}, folder_of)
    return {key: counted_in(records, copies[key].producer, copies[key].at, places) for key, records in shared.items()}


def accounts_of(answers: Sequence[Held]) -> list[tuple[str, ...]]:
    """For each of `answers`, the accounts it may be counted for: those that write into the folder of the record it is
    counted in (more than one where they share a folder), none where that folder is no account's.

    The other holders of an answer are looked for under the record names of its producer and of the record it was read
    from, in every account's folder: a tab that moved to another account and a fork leave a copy there.
    """
    folder_of = account_folders()
    names = _folder_names()
    read = {path: _record(str(path), names.get(_config.entity_key(path.parent.parent), ""), status)
            for path in {answer.path for answer in answers} if (status := _status(str(path))) is not None}
    held: dict[Record, list[Held]] = defaultdict(list)
    for answer in answers:
        if (record := read.get(answer.path)) is not None:
            held[record].append(answer)
    homes: dict[str, Record] = {}
    if len(set(folder_of.values())) > 1:
        _add_other_holders(held, answers, names)
        homes = counted_records(held, folder_of)
    found: list[tuple[str, ...]] = []
    for answer in answers:
        record = homes.get(answer.message_id) or read.get(answer.path)
        folder = record.folder if record is not None else ""
        found.append(tuple(account for account, theirs in folder_of.items() if folder and theirs == folder))
    return found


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
                if copies := [wanted[key] for key in _answer_ids(path) & wanted.keys()]:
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


def _answer_ids(path: str) -> set[str]:
    found: set[str] = set()
    for row in _answer_rows(path):
        message = row.get("message")
        if isinstance(message, dict) and message.get("id"):
            found.add(str(message["id"]))
    return found


def _answer_rows(path: str) -> Iterable[dict]:
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if '"assistant"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and row.get("type") == "assistant":
                    yield row
    except OSError:
        logger.info("record not read for its answers: %s", path, exc_info=True)


def _load_places(sessions: set[str], folder_of: Mapping[str, str]) -> dict[str, list[tuple[float, str]]]:
    """Where each of `sessions` was and when, from the usage-window log (`rate_limits_log`), as
    `answer_home.Places`. Without a log that can be read, nothing."""
    places: dict[str, list[tuple[float, str]]] = defaultdict(list)
    path = _config.RATE_LIMITS_LOG_PATH
    if not path:
        return places
    try:
        with open(os.path.expanduser(path), encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                    session, account, at = row["session_id"], row["account_id"], float(row["timestamp"])
                    if session in sessions and account:
                        places[session].append((at, folder_of.get(account, "")))
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        logger.info("usage-window log not read for cost: %s", path, exc_info=True)
    for rows in places.values():
        rows.sort()
    return places
