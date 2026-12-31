"""The notes the tabs are told once: a change of Deck the repo declares (`backend/deck/changes/deck_changes.json`) or a notice a tab put out (`tabs deck notice add`).
What a note is, how one is read from its JSON or from the declaration file, which tabs it still reaches, and the message a tab gets. Pure.

A note has an `id` (the key of "told once": a note is never sent again under the same id), a `title`, `what` changed and what the tab does (`do`). It also says when it
is told (`when`), to which tiers (`to`), until which day (`until`), when it was put out (`at`) and by which way (`issued_by`); a note that says none of these, as one
of a machine of an older version does, reads with the values `note_of` gives. Used by `doors/change_notice.py` and `doors/change_notice_post.py`.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Collection, Mapping

from backend.jsonl.jsonl_predicates import client_envelope

NOTE_FIELDS = ("id", "title", "what", "do")
# When a note is told: at once to the running tabs, or only when a tab next asks for its rows.
WHEN_NOW = "now"
WHEN_NEXT_START = "next_start"
WHENS = (WHEN_NEXT_START, WHEN_NOW)
# By which way a note was put out: declared in the repo (a change of Deck), or by the command of a tab.
BY_DECLARATION = "declaration"
BY_COMMAND = "command"
ISSUERS = (BY_DECLARATION, BY_COMMAND)
# For how many days after it was put out a note that names no `until` is told.
KEPT_DAYS = 14
# The length of a day written `YYYY-MM-DD`: an `at` that long names its day only.
DAY_LENGTH = 10
_DAY_AT_THE_HEAD = re.compile(r"(\d{4}-\d{2}-\d{2})-")
_HEADINGS = {BY_DECLARATION: "Deck が変わりました", BY_COMMAND: "器の知らせ"}


@dataclass(frozen=True, slots=True)
class ChangeNote:
    """One note for the tabs: its `id`, a one-line `title`, `what` changed and what the tab does (`do`). `to` holds tier ids (none = every tier), `until` is the last
    day it is told (None = no end), `at` the day or the time with its offset it was put out (None = not known)."""

    id: str
    title: str
    what: str
    do: str
    when: str = WHEN_NEXT_START
    to: tuple[str, ...] = ()
    until: date | None = None
    at: str | None = None
    issued_by: str = BY_DECLARATION

    def as_json(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "what": self.what, "do": self.do, "when": self.when, "to": list(self.to),
                "until": self.until.isoformat() if self.until else None, "at": self.at, "issued_by": self.issued_by}

    def is_expired(self, today: date) -> bool:
        return self.until is not None and today > self.until

    def precedes(self, opened_at: int) -> bool:
        """Whether the note was put out before a tab opened at `opened_at` (epoch seconds; 0 = not known). A note dated by its day only may have been put out
        at any time of that day, so it precedes only the tabs opened on a later day."""
        if self.at is None or opened_at <= 0:
            return False
        if len(self.at) == DAY_LENGTH:
            return date.fromisoformat(self.at) < date.fromtimestamp(opened_at)
        return datetime.fromisoformat(self.at).timestamp() < opened_at

    def reaches(self, tier_ids: Collection[str], opened_at: int, today: date) -> bool:
        """Whether the note is still for a tab: `tier_ids` are the tab's tier and the tiers above it, `opened_at` when the tab was opened."""
        named = not self.to or not set(self.to).isdisjoint(tier_ids)
        return named and not self.is_expired(today) and not self.precedes(opened_at)


def note_of(found: Mapping[str, Any]) -> ChangeNote:
    """A note from its JSON. What it does not say is: `when` the next start, `to` every tier, `at` the day at the head of its id (else not known), `until`
    `KEPT_DAYS` after `at` (no end with no `at`), `issued_by` the declaration. `ValueError` for a text that holds nothing and for a value that is none of its kind."""
    for name in NOTE_FIELDS:
        value = found.get(name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"a change of Deck needs a text for `{name}`")
    at = _moment_of(found.get("at"), found["id"].strip())
    return ChangeNote(*(found[name].strip() for name in NOTE_FIELDS), when=_one_of(found, "when", WHENS), to=_tiers_of(found.get("to")),
                      until=_until_of(found.get("until"), at), at=at, issued_by=_one_of(found, "issued_by", ISSUERS))


def _one_of(found: Mapping[str, Any], name: str, known: tuple[str, ...]) -> str:
    """The value of `name`, one of `known`; the first of them when it is not said."""
    value = found.get(name)
    if value is None:
        return known[0]
    if value not in known:
        raise ValueError(f"`{name}` of a change of Deck is one of {', '.join(known)}")
    return value


def _tiers_of(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(one, str) and one.strip() for one in value):
        raise ValueError("`to` of a change of Deck is a list of tier ids")
    return tuple(one.strip() for one in value)


def _moment_of(value: Any, note_id: str) -> str | None:
    """`at` as it is kept: the value when it is a day or a time with its offset, the day at the head of the id when nothing is said."""
    if value is None:
        head = _DAY_AT_THE_HEAD.match(note_id)
        if head is None:
            return None
        try:
            return date.fromisoformat(head.group(1)).isoformat()
        except ValueError:
            return None
    if not isinstance(value, str):
        raise ValueError("`at` of a change of Deck is a text")
    if len(value) == DAY_LENGTH:
        date.fromisoformat(value)
    elif datetime.fromisoformat(value).tzinfo is None:
        raise ValueError("`at` of a change of Deck names its offset")
    return value


def _until_of(value: Any, at: str | None) -> date | None:
    if value is None:
        return date.fromisoformat(at[:DAY_LENGTH]) + timedelta(days=KEPT_DAYS) if at else None
    if not isinstance(value, str):
        raise ValueError("`until` of a change of Deck is a day")
    return date.fromisoformat(value)


def parse_changes(text: str) -> list[ChangeNote]:
    """The notes of a declaration file (`{"changes": [...]}`), in the order written. `ValueError` for a file that is not that, or two notes of one id."""
    body = json.loads(text)
    found = body.get("changes") if isinstance(body, dict) else None
    if not isinstance(found, list):
        raise ValueError("the declaration of the changes of Deck is a JSON object with a list `changes`")
    notes = [note_of(one) for one in found]
    ids = [note.id for note in notes]
    if len(set(ids)) != len(ids):
        raise ValueError("two changes of Deck carry the same id")
    return notes


def change_text(note: ChangeNote, opening: str) -> str:
    """The message a tab gets for `note`: the client's `opening` line, then a block that names the note, says what changed and what the tab does."""
    return client_envelope(opening, "deck-notice", f"{_HEADINGS[note.issued_by]}: {note.title}\n何が変わったか: {note.what}\nあなたがする事: {note.do}",
                           {"kind": "changed", "change": note.id})
