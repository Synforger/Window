"""Who made a call that another machine carried here: the tab of that machine, or its operator at its screen.

A call carried from the other machine (`relay_take.py`) is run by the same door the tab or the screen would have used here, with this caller in place of the one the door
finds from the tab's id (the tab is not one of this machine's). It is on the ASGI scope of that one call (`RELAYED_CALLER_KEY`), which nothing a client sends can set. Its writer
is recorded as `<machine>:<tab id>` (a tab) or `operator@<machine>` (the operator at that machine's screen, as `decision_door.peer_writer`), so the record says which machine's
tab or screen wrote.

Used by `relay_take.py`, `routes/deck.py` and `routes/deck_operator.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi import Request

from backend.deck.doors.caller import Caller
from backend.deck.doors.decision_door import peer_writer
from backend.deck.rules.dates import parse_time
from backend.deck.vocabulary import WriterKind
from backend.deck.writer import Writer

#: The key of the ASGI scope that holds the caller of a carried call.
RELAYED_CALLER_KEY = "deck_relayed_caller"
#: The separator of the machine and the tab in the id of a tab of another machine.
TAB_SEPARATOR = ":"
#: The kinds of what a call carries from the record of the operator (`--operator-said`: what was last typed; `--operator-quote`: a quote found in the record;
#: `--operator-ran`: the time, and nothing else, of the last command they ran with `!`, which is not words of theirs).
SAID = "said"
QUOTE = "quote"
RAN = "ran"
#: The place a carried call works in: no folder of this machine, so no boundary holds it and a book named by default is the personal one.
NO_FOLDER = Path("/")


@dataclass(frozen=True, slots=True)
class OperatorWords:
    """What a write rests on of the operator's, as the sending machine read it from its own record of the tab's conversation: their words, or (`RAN`) the time
    of a command they ran."""

    kind: str
    text: str

    def as_json(self) -> dict[str, str]:
        return {"kind": self.kind, "text": self.text}

    @property
    def quoted(self) -> bool:
        return self.kind == QUOTE


def words_of(raw: object) -> OperatorWords | None:
    """The words a call body carries (`{kind, text}`), or None for none or for a form that is not one (the text of `RAN` is a time and nothing else)."""
    if not isinstance(raw, dict) or raw.get("kind") not in (SAID, QUOTE, RAN) or not isinstance(raw.get("text"), str) or not raw["text"].strip():
        return None
    if raw["kind"] == RAN and parse_time(raw["text"]) is None:
        return None
    return OperatorWords(raw["kind"], raw["text"])


@dataclass(frozen=True, slots=True)
class RelayedCaller(Caller):
    """The caller of a call carried from `machine` (its name here): a tab of it (`tab_id` is `<machine>:<its id>`), or its operator (`from_screen`)."""

    machine: str
    from_screen: bool
    operator_words: OperatorWords | None

    @property
    def writer(self) -> Writer:
        if self.from_screen:
            return peer_writer(self.machine)
        return Writer(WriterKind.TAB, self.tab_id, tier=self.tier_id)


def relayed_tab(machine: str, tab: str, tier: str, words: OperatorWords | None) -> RelayedCaller:
    """The tab `tab` of the tier `tier` of the machine `machine`."""
    return RelayedCaller(f"{machine}{TAB_SEPARATOR}{tab}", tier, NO_FOLDER, machine, False, words)


def relayed_screen(machine: str) -> RelayedCaller:
    """The operator at the screen of the machine `machine`."""
    return RelayedCaller("", "", NO_FOLDER, machine, True, None)


def relayed_caller_of(request: Request) -> RelayedCaller | None:
    """The caller a carried call was run for, or None for a call that came the ordinary way."""
    found: Any = request.scope.get(RELAYED_CALLER_KEY)
    return found if isinstance(found, RelayedCaller) else None
