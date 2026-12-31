"""Which stops the operator and the senders of messages are told about. Pure: it takes what was read about the tabs and
what was told before, and answers; it reads no file and no state.

A stop of a whole login is told once, and again only after the login has worked since (some tab on it answered without
an error). A stop of one conversation is told once for that stop.

Used by `alert_patrol.py`.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from backend.tab_stop.stop_kinds import is_login_wide

# A stop is told only once it has stood this long: Claude Code retries some errors by itself right after writing them.
SETTLE_SEC = 30
# A stop older than this is not told: the patrol sees one within two looks, so only a backend that was down longer, or
# a stop from before this feature ran, leaves an older one.
MAX_AGE_SEC = 60 * 60


@dataclass(frozen=True)
class BlockedTab:
    """A tab whose conversation ends in an error no message gets past: its login, the kind of the stop, the uuid and time
    of the error row, and the address of the tab to tell that its message met it ("" for none)."""
    tab: str
    login: str
    kind: str
    stop: str
    at: float
    sender: str = ""


@dataclass(frozen=True)
class Told:
    """A telling that still holds: when it was made, and for a stop of a whole login, which login ("" for the telling of
    one stop)."""
    at: float
    login: str = ""


@dataclass(frozen=True)
class Verdict:
    """The stops to tell the operator about, the stops to tell their sender about, and the tellings that hold from now."""
    operator: list[BlockedTab]
    senders: list[BlockedTab]
    told: dict[str, Told]


def alert_key(blocked: BlockedTab) -> str:
    """The name under which the telling of this stop to the operator is remembered."""
    return login_key(blocked.login, blocked.kind) if is_login_wide(blocked.kind) else f"stop:{blocked.stop}"


def login_key(login: str, kind: str) -> str:
    """The name of the telling about a stop of a whole login."""
    return f"login:{login}:{kind}"


def judge(blocked: Iterable[BlockedTab], told: Mapping[str, Told], last_ok: Mapping[str, float], now: float) -> Verdict:
    """What to tell about the tabs `blocked`. `told` is what was told before, `last_ok` the time of the newest answer
    without an error of each login."""
    held = {key: telling for key, telling in told.items() if _still_holds(telling, last_ok, now)}
    operator: list[BlockedTab] = []
    senders: list[BlockedTab] = []
    for stop in sorted(blocked, key=lambda item: item.at):
        is_wide = is_login_wide(stop.kind)
        if not SETTLE_SEC <= now - stop.at <= MAX_AGE_SEC or is_wide and stop.at <= last_ok.get(stop.login, 0.0):
            continue
        telling = Told(at=now, login=stop.login if is_wide else "")
        key = alert_key(stop)
        if key not in held:
            held[key] = telling
            operator.append(stop)
        sender_key = f"sender:{stop.sender}:{key}"
        if stop.sender and sender_key not in held:
            held[sender_key] = telling
            senders.append(stop)
    return Verdict(operator, senders, held)


def _still_holds(telling: Told, last_ok: Mapping[str, float], now: float) -> bool:
    """A telling about a login holds until the login works again; one about a single stop until the stop is too old to
    be told anyway."""
    if telling.login:
        return last_ok.get(telling.login, 0.0) <= telling.at
    return now - telling.at <= MAX_AGE_SEC
