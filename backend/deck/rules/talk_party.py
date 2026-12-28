"""How a tab is written between two machines. A book writes a tab of the machine that keeps it by its id and a tab of another machine as
`<machine>:<id>`; a screen reads the tabs of its own machine by their ids and the others with their machine. Pure. Used by the doors of the talks and
of a row's conversation.
"""
from __future__ import annotations

from typing import Collection

SEPARATOR = ":"


def machine_and_tab(written: str, *, keeper: str, machines: Collection[str]) -> tuple[str, str]:
    """`(machine, tab id)` of a tab as a book of the machine `keeper` writes it; `machines` are the other machines it knows. A text that names none of
    them before a `:` is a tab of the keeper, as it is written."""
    machine, separator, tab = written.partition(SEPARATOR)
    if separator and tab and (machine == keeper or machine in machines):
        return machine, tab
    return keeper, written


def written_for(machine: str, tab: str, reader: str) -> str:
    """The tab `tab` of `machine` as the machine `reader` writes it."""
    return tab if machine == reader else f"{machine}{SEPARATOR}{tab}"
