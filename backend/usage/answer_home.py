"""Which conversation record an answer is counted in when more than one holds it, and which account it is counted for. A
tab that moves to another account, and a fork, carry a conversation on in a new record that copies the earlier lines, so
one answer is in two records or more; a tab that moves between accounts that share their records folder goes on in the
same record, so the record does not tell the account by itself. Pure: no file and no clock (= `answer_accounts.py` reads
what these judge).
"""
from __future__ import annotations

from bisect import bisect_left
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

#: How far from an answer a row of the usage-window log may be and still say which account the conversation was on then.
#: The rows that match are within 5 seconds of their answer (x 12)
ROW_REACH_SEC = 60

#: A session id → the (epoch seconds, account id) of its rows in the usage-window log, in the order of time
LogRows = Mapping[str, Sequence[tuple[float, str]]]


@dataclass(frozen=True)
class Record:
    """One conversation record. `folder` is the records folder it is under: accounts that share a folder are one here.
    `born` is when the file was made, in epoch seconds."""

    path: str
    session: str
    folder: str
    born: float


def original_of(holders: Sequence[Record], producer: str) -> Record:
    """The one of `holders` that an answer made by the session `producer` was first written into: the record of that
    session, or else the record made first."""
    ordered = sorted(holders, key=lambda record: (record.born, record.path))
    return next((record for record in ordered if record.session == producer), ordered[0])


def logged_account(rows: LogRows, sessions: Iterable[str], at: float) -> str | None:
    """The account of the row nearest to `at` among the rows of `sessions`; None when none is within `ROW_REACH_SEC`."""
    near: list[tuple[float, str]] = []
    for session in sessions:
        held = rows.get(session, ())
        index = bisect_left(held, (at, ""))
        near.extend((abs(stamp - at), account) for stamp, account in held[max(index - 1, 0):index + 1])
    distance, account = min(near, default=(0.0, ""))
    return account if account and distance <= ROW_REACH_SEC else None


def told_by_folder(writers: Sequence[str], marks: Mapping[str, str | None]) -> tuple[str, ...]:
    """The accounts a records folder tells: `writers` (those that write into it) when it is one account, or several that
    are logged in to one login (`marks`, account → the mark of its login). Otherwise none: a folder that several logins
    share does not say whose an answer is."""
    logins = {marks.get(account) for account in writers}
    if len(writers) == 1 or (len(logins) == 1 and None not in logins):
        return tuple(writers)
    return ()
