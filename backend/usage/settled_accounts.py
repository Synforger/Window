"""The answers counted that nothing later is expected to change, kept so that their accounts are told once. Each is kept
with what it was told from, and the whole store with what all were told from. No file and no clock (=
`answer_accounts.py` judges what is settled and whether what it was told from still holds). Used by
`answer_accounts.counted_answers`, for a caller that asks about the same answers again and again.
"""
from __future__ import annotations

from collections.abc import Collection, Hashable
from typing import Any, NamedTuple


class Told(NamedTuple):
    """One answer as it was counted (`answer_accounts.Counted`), the paths of the records that held it then (None for
    one: its record) and, when the log did not tell, the record whose login notes were asked with the revision they had
    (`RecordLogins.load_revised`)."""

    counted: Any
    holders: tuple[str, ...] | None
    noted: tuple[str, int] | None


class SettledAccounts:
    """The told answers by their key (`answer_accounts.answer_key`)."""

    def __init__(self) -> None:
        self._basis: Hashable = None
        self._told: dict[Hashable, Told] = {}

    def rebase(self, basis: Hashable) -> None:
        """Take `basis` as what every answer is told from now. Everything is forgotten when it is another than before."""
        if basis != self._basis:
            self._basis = basis
            self._told = {}

    def get(self, key: Hashable) -> Told | None:
        """What is kept for the answer `key`, or None."""
        return self._told.get(key)

    def add(self, key: Hashable, told: Told) -> None:
        """Keep `told` for the answer `key`, in the place of what was kept for it."""
        self._told[key] = told

    def remove_records(self, paths: Collection[str]) -> None:
        """Forget the answers that any of the records at `paths` held."""
        if not paths:
            return
        self._told = {key: told for key, told in self._told.items()
                      if not any(path in paths for path in told.holders or (told.counted.record.path,))}
