"""What a row has used, part by part: the side (the tab that holds it or its child tabs), the account whose window it
came out of, the machine that counted it, the day, the % of that account's 7-day window, the weight of 1% of it and, on
the head side, the hours. The same values cross between the machines as JSON.

Pure. Made by `doors/spent_count.py` and `service/spent_service.py`, kept by `store/spent_part_rows.py`, read by
`rules/account_use.py`.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone

from backend.deck.rules.totals import DIGITS

HEAD = "head"
CHILDREN = "children"
SIDES = (HEAD, CHILDREN)
#: The measure of a part each actual field of a row is kept in
ACTUAL_PARTS = {"actual_head_pct": (HEAD, "pct"), "actual_children_pct": (CHILDREN, "pct"), "actual_hours": (HEAD, "hours")}
#: The clock the day of a use is told in
JAPAN = timezone(timedelta(hours=9))


@dataclass(frozen=True, slots=True)
class SpentPart:
    """`pct` is None in a part that holds hours alone, `hours` in one that holds a % alone. `account` is None where no
    account is told for what was used. `assumed` says the account and the day were not read from the records: the account
    of the table and the day of the done stand in. `provisional` says that the table used was not the one of the machine of
    the tab that wrote it, which had not been received yet. `hour` is the hour of the
    day in Japan the use fell in (0 to 23), None where only the day is known: a window resets within a day."""

    side: str
    account: str | None
    machine: str
    day: str
    pct: float | None = None
    cost_per_pct: float | None = None
    hours: float | None = None
    assumed: bool = False
    provisional: bool = False
    hour: int | None = None

    def as_json(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_json(cls, body: object) -> SpentPart | None:
        """The part `as_json` wrote, or None for a body that is not one."""
        if not isinstance(body, dict) or body.get("side") not in SIDES:
            return None
        account, machine, day, assumed = (body.get(name) for name in ("account", "machine", "day", "assumed"))
        provisional = body.get("provisional", False)
        hour = body.get("hour")  # a machine of the version before tells none
        numbers = [body.get(name) for name in ("pct", "cost_per_pct", "hours")]
        if not (account is None or isinstance(account, str)) or not all(isinstance(flag, bool) for flag in (assumed, provisional)):
            return None
        if not all(isinstance(text, str) for text in (machine, day)):
            return None
        if not all(number is None or isinstance(number, (int, float)) for number in numbers):
            return None
        if not (hour is None or (isinstance(hour, int) and not isinstance(hour, bool) and 0 <= hour <= 23)):
            return None
        return cls(body["side"], account, machine, day, *numbers, assumed, provisional, hour)


def japan_day(moment: datetime) -> str:
    """The day (`YYYY-MM-DD`) of `moment` in Japan."""
    return moment.astimezone(JAPAN).date().isoformat()


def japan_hour(moment: datetime) -> int:
    """The hour (0 to 23) of `moment` in Japan."""
    return moment.astimezone(JAPAN).hour


def grouped(parts: Sequence[SpentPart]) -> list[SpentPart]:
    """`parts` with those that differ in their amounts alone added into one."""
    found: dict[tuple, SpentPart] = {}
    for part in parts:
        key = (part.side, part.account, part.machine, part.day, part.hour, part.cost_per_pct, part.assumed, part.provisional)
        held = found.get(key)
        found[key] = part if held is None else replace(held, pct=_sum(held.pct, part.pct), hours=_sum(held.hours, part.hours))
    return list(found.values())


def replaced(parts: Sequence[SpentPart], side: str, measure: str, new: Sequence[SpentPart]) -> list[SpentPart]:
    """`parts` with the `measure` (`pct` or `hours`) of `side` taken from `new` alone. A part left with neither amount is
    dropped."""
    emptied = {measure: None, **({"cost_per_pct": None} if measure == "pct" else {})}
    kept = [replace(part, **emptied) if part.side == side else part for part in parts]
    other = "hours" if measure == "pct" else "pct"
    taken = [replace(part, **{other: None, **({"cost_per_pct": None} if measure == "hours" else {})})
             for part in new if part.side == side and getattr(part, measure) is not None]
    return grouped([part for part in [*kept, *taken] if part.pct is not None or part.hours is not None])


def recounted(parts: Sequence[SpentPart], machine: str, counted: Sequence[SpentPart], fields: Sequence[str]) -> list[SpentPart]:
    """`parts` with the amounts of the actual fields `fields` that `machine` counted before taken from `counted`, what it
    counts now; what other machines counted stays."""
    mine = [part for part in parts if part.machine == machine]
    for name in fields:
        mine = replaced(mine, *ACTUAL_PARTS[name], counted)
    return [*(part for part in parts if part.machine != machine), *mine]


def shared_out(given: Sequence[SpentPart], counted: Sequence[SpentPart], measure: str) -> list[SpentPart] | None:
    """The amount of `given` (assumed parts of one side) shared among `counted` as they are to each other, the total as it
    was: a % through what each part cost, hours as they are. None where the shares cannot be told."""
    def worth(part: SpentPart) -> float | None:
        if measure == "hours":
            return part.hours
        return None if part.pct is None or part.cost_per_pct is None else part.pct * part.cost_per_pct

    totals, shares = [worth(part) for part in given], [worth(part) for part in counted]
    if None in totals or None in shares or not sum(shares) or any(part.assumed for part in counted):
        return None
    factor = sum(totals) / sum(shares)
    return [replace(part, **{measure: round(getattr(part, measure) * factor, DIGITS)}) for part in counted]


def _sum(mine: float | None, theirs: float | None) -> float | None:
    if mine is None or theirs is None:
        return theirs if mine is None else mine
    return mine + theirs
