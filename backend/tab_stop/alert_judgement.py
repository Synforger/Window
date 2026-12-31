"""Which stops the operator and the senders of messages are told about. Pure: it takes what was read about the tabs and
what was remembered, and answers; it reads no file and no state.

A stop of a whole login is told once, and again only after the login has worked since: a turn that began after the error
that was told got an answer on it. A turn already under way then may still answer on the sign-in it started with, so its
answer says nothing. A stop of one conversation is told once for that stop.

A record does not name the login its rows were made on, and a tab can be moved to another account afterwards. So a row
belongs to the login its tab was on when the patrol first saw it.

Used by `alert_patrol.py`.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

from backend.tab_stop.stop_kinds import is_login_wide

# A stop is told only once it has stood this long: Claude Code retries some errors by itself right after writing them.
SETTLE_SEC = 30
# A stop older than this is not told: the patrol sees one within two looks, so only a backend that was down longer, or
# a stop from before this feature ran, leaves an older one.
MAX_AGE_SEC = 60 * 60


@dataclass(frozen=True)
class BlockedTab:
    """A tab whose conversation ends in an error no message gets past: its account and login, the kind of the stop, the
    uuid and time of the error row, the address of the tab to tell that its message met it ("" for none) and that tab's
    login when it is a tab of this machine."""
    tab: str
    account: str
    login: str
    kind: str
    stop: str
    at: float
    sender: str = ""
    sender_login: str = ""


@dataclass(frozen=True)
class AnsweredTab:
    """A tab that got an answer without an error: its login, and when the turn of its newest such answer began."""
    tab: str
    login: str
    at: float


@dataclass(frozen=True)
class Sighting:
    """The login (and account) a tab was on when the patrol first saw a row of its record, and the time of the row."""
    login: str
    at: float
    account: str = ""


@dataclass(frozen=True)
class Told:
    """A telling that still holds: when it was made, the time of the error told about, and for a stop of a whole login,
    which login ("" for the telling of one stop)."""
    at: float
    since: float
    login: str = ""


@dataclass(frozen=True)
class Memory:
    """What the patrol keeps between looks: the tellings that hold (by name), the sighting of each error row (by uuid)
    and of each tab's newest answer (by tab)."""
    told: Mapping[str, Told] = field(default_factory=dict)
    stops: Mapping[str, Sighting] = field(default_factory=dict)
    answers: Mapping[str, Sighting] = field(default_factory=dict)


@dataclass(frozen=True)
class Verdict:
    """The stops to tell the operator about, the stops to tell their sender about, and what to remember from now."""
    operator: list[BlockedTab]
    senders: list[BlockedTab]
    memory: Memory


def alert_key(blocked: BlockedTab) -> str:
    """The name under which the telling of this stop to the operator is remembered."""
    return login_key(blocked.login, blocked.kind) if is_login_wide(blocked.kind) else f"stop:{blocked.stop}"


def login_key(login: str, kind: str) -> str:
    """The name of the telling about a stop of a whole login."""
    return f"login:{login}:{kind}"


def judge(blocked: Iterable[BlockedTab], answered: Iterable[AnsweredTab], memory: Memory, now: float) -> Verdict:
    """What to tell about the tabs `blocked`, given the answers `answered` and what was remembered."""
    answers = _sighted_answers(answered, memory.answers, now)
    last_ok: dict[str, float] = {}
    for seen in answers.values():
        last_ok[seen.login] = max(last_ok.get(seen.login, 0.0), seen.at)
    stops = {uuid: seen for uuid, seen in memory.stops.items() if now - seen.at <= MAX_AGE_SEC}
    placed: list[BlockedTab] = []
    for item in blocked:
        if now - item.at <= MAX_AGE_SEC:
            seen = stops.setdefault(item.stop, Sighting(item.login, item.at, item.account))
            placed.append(replace(item, login=seen.login, account=seen.account))
    held = {key: telling for key, telling in memory.told.items() if _still_holds(telling, last_ok, now)}
    operator: list[BlockedTab] = []
    senders: list[BlockedTab] = []
    for stop in sorted(placed, key=lambda item: item.at):
        is_wide = is_login_wide(stop.kind)
        if now - stop.at < SETTLE_SEC or is_wide and stop.at <= last_ok.get(stop.login, 0.0):
            continue
        telling = Told(at=now, since=stop.at, login=stop.login if is_wide else "")
        key = alert_key(stop)
        if key not in held:
            held[key] = telling
            operator.append(stop)
        # A sender on the same stopped login meets the stop itself: a message would only wake it to fail.
        sender_key = f"sender:{stop.sender}:{key}"
        if stop.sender and not (is_wide and stop.sender_login == stop.login) and sender_key not in held:
            held[sender_key] = telling
            senders.append(stop)
    return Verdict(operator, senders, Memory(held, stops, answers))


def _sighted_answers(answered: Iterable[AnsweredTab], seen: Mapping[str, Sighting], now: float) -> dict[str, Sighting]:
    """Each tab's newest answer, on the login it was first seen on. A closed tab's stays while it can still matter."""
    answers = {tab: sighting for tab, sighting in seen.items() if now - sighting.at <= MAX_AGE_SEC}
    for answer in answered:
        before = seen.get(answer.tab)
        is_same = before is not None and before.at == answer.at
        answers[answer.tab] = before if is_same else Sighting(answer.login, answer.at)
    return answers


def _still_holds(telling: Told, last_ok: Mapping[str, float], now: float) -> bool:
    """A telling about a login holds until the login works again; one about a single stop until the stop is too old to
    be told anyway."""
    if telling.login:
        return last_ok.get(telling.login, 0.0) <= telling.since
    return now - telling.at <= MAX_AGE_SEC
