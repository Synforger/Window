"""The amounts of a book's rows said by account: reads the tables of accounts by tier and the yardsticks of this machine and
of the others, which of them speaks for each row (that of the machine of the tab that wrote it last), the parts the rows
have used and the stamps of their estimates, and gives them to `rules/account_use.py`. Reads only. Used by
`doors/book_reader.py`, `doors/book_picture.py` and `doors/outlook.py`.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence, TypeVar

from backend.deck.doors.yardstick import Yardstick
from backend.deck.item import Item
from backend.deck.rules.account_use import MachineTable, Reckoning, holds_a_value, uses_of_rows
from backend.deck.rules.last_writer import last_tab_writer
from backend.deck.rules.outlook_window import holder_of
from backend.deck.service import read_service
from backend.deck.store.deck_database import DeckDatabase, kept_of

Found = TypeVar("Found")


def read_reckoning(database: DeckDatabase, yardstick: Yardstick | None = None,
                   machines: Mapping[int, str] | None = None) -> Reckoning:
    """What it takes to say the amounts of the rows of the book by account. `yardstick` and `machines` (`machines_of_rows`)
    are read here when the caller has not."""
    yardstick = yardstick or Yardstick.read()
    machines = machines_of_rows(database, yardstick) if machines is None else machines
    tables = {machine: _table(yardstick.of_machine(machine)) for machine in {None, *machines.values()}}
    return Reckoning(lambda item_id: tables[machines.get(item_id)],
                     _of_the_record(database, "spent_parts", lambda: read_service.spent_parts_of_all(database)),
                     _of_the_record(database, "estimate_stamps", lambda: read_service.estimate_stamps_of_all(database)))


def account_uses(database: DeckDatabase, items: Sequence[Item],
                 wanted: Sequence[Item] | None = None) -> dict[int, dict[str, Any] | None]:
    """The `account_use` of each row of `items` that holds a value or has one under it, by row id. `items` is every row of the
    book; `wanted` names the rows asked for (every row when left out)."""
    by_id = {item.id: item for item in items}
    uses = uses_of_rows(items, lambda item: holder_of(item, by_id), read_reckoning(database), wanted)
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
    return {item_id: machine for item_id, writer in _last_writers(database).items()
            if (machine := yardstick.machine_of(writer)) is not None}


def _last_writers(database: DeckDatabase) -> dict[int, str]:
    """The tab that wrote each row carried from another machine last (which machine a tab is on is the configuration's, asked each time)."""
    def read() -> dict[int, str]:
        deciding = read_service.last_events_of_rows_carried(database, lambda event: last_tab_writer([event]) is not None)
        return {event.item_id: event.writer_id for event in deciding}
    return _of_the_record(database, "last_tab_writers", read)


def _of_the_record(database: DeckDatabase, name: str, read: Callable[[], Found]) -> Found:
    """What `read` found in the book, kept under `name` until the book changes (`store/deck_database.py:kept_of`), since only the book
    says it. Shared by the calls: a caller only reads it."""
    with database.reading() as connection:
        kept = kept_of(connection)
        if kept is None:
            return read()
        if name not in kept:
            kept[name] = read()
        return kept[name]


def _table(yardstick: Yardstick) -> MachineTable:
    return MachineTable(yardstick.accounts_of, yardstick.weight_of)
