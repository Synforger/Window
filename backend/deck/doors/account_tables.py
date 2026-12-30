"""The amounts of a book's rows said by account: reads the tables of accounts by tier and the yardsticks of this machine and
of the others, which of them speaks for each row (that of the machine of the tab that wrote it last), the parts the rows
have used and the stamps of their estimates, and gives them to `rules/account_use.py`. Reads only. Used by
`doors/book_reader.py`, `doors/book_picture.py` and `doors/outlook.py`.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from backend.deck.doors.yardstick import Yardstick
from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.rules.account_use import MachineTable, Reckoning, holds_a_value, uses_of_rows
from backend.deck.rules.last_writer import last_tab_writer
from backend.deck.rules.outlook_window import holder_of
from backend.deck.service import read_service
from backend.deck.store.deck_database import DeckDatabase


def read_reckoning(database: DeckDatabase, yardstick: Yardstick | None = None,
                   machines: Mapping[int, str] | None = None) -> Reckoning:
    """What it takes to say the amounts of the rows of the book by account. `yardstick` and `machines` (`machines_of_rows`)
    are read here when the caller has not."""
    yardstick = yardstick or Yardstick.read()
    machines = machines_of_rows(database, yardstick) if machines is None else machines
    tables = {machine: _table(yardstick.of_machine(machine)) for machine in {None, *machines.values()}}
    return Reckoning(lambda item_id: tables[machines.get(item_id)], read_service.spent_parts_of_all(database),
                     read_service.estimate_stamps_of_all(database))


def account_uses(database: DeckDatabase, items: Sequence[Item]) -> dict[int, dict[str, Any] | None]:
    """The `account_use` of each row of `items` that holds a value or has one under it, by row id."""
    by_id = {item.id: item for item in items}
    uses = uses_of_rows(items, lambda item: holder_of(item, by_id), read_reckoning(database))
    return {item_id: use.as_json() for item_id, use in uses.items()}


def accounts_read_at(database: DeckDatabase) -> str | None:
    """When the table of another machine that the amounts of the book rest on was last received (the earliest, where they
    rest on several); None where they rest on this machine's alone."""
    yardstick = Yardstick.read()
    machines = machines_of_rows(database, yardstick)
    if not machines:
        return None
    reckoning = read_reckoning(database, yardstick, machines)
    used = {machines.get(item.id) for item in read_service.list_items(database) if holds_a_value(item, reckoning)}
    return min((yardstick.others[machine].received_at for machine in used if machine in yardstick.others), default=None)


def machines_of_rows(database: DeckDatabase, yardstick: Yardstick) -> dict[int, str]:
    """The rows whose last tab is on another machine → that machine."""
    if not yardstick.peers:
        return {}
    lines: dict[int, list[Event]] = {}
    for event in read_service.events_of_rows_carried(database):
        lines.setdefault(event.item_id, []).append(event)
    return {item_id: machine for item_id, events in lines.items()
            if (machine := yardstick.machine_of(last_tab_writer(events))) is not None}


def _table(yardstick: Yardstick) -> MachineTable:
    return MachineTable(yardstick.accounts_of, yardstick.weight_of)
