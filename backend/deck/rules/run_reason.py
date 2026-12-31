"""Why a row was put into the run: the reason the line that writes `run_at` keeps (`REASON_KEY` of its payload), and the shape the screens and
`tabs deck show` read it in. There are six forms: the operator pressed run on the screen, a request of theirs in a conversation (their words, as the
backend read them from its record; never the text a tab wrote), a row they made or gave on the screen that a tab put in with no words, a row
needed first by a row in the run, a row Deck put in because the operator answered what it waited on, and a row Deck put in because the row of the run before it was closed. A line written before the reason was kept has none. Pure. Used by `service/run_service.py` and
`service/row_origin_service.py`.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence

from backend.deck.event import Event
from backend.deck.rules.approval_line import Words, asked_words
from backend.deck.rules.request_words import without_input_marks
from backend.deck.vocabulary import EventKind, WriterKind

REASON_KEY = "run_reason"
SCREEN = "screen"
TALK = "talk"
GIVEN = "given"
NEEDED = "needed"
ANSWERED = "answered"
AFTER_DONE = "after_done"
AFTER_CANCEL = "after_cancel"
# Only read: a row put in before the reason was kept.
UNKNOWN = "unknown"

# The most characters of the operator's words a row is answered with: an utterance may hold a whole pasted document, and every row of a book goes to
# the screen. The record keeps all of them.
SHOWN_WORDS_CHARS = 500


def by_screen() -> dict[str, Any]:
    return {"kind": SCREEN}


def by_tab(events: Sequence[Event], *, carried: Words | None, needed_by: int | None) -> dict[str, Any]:
    """The reason of a row a tab puts in, from the record of the row (`events`): the words its write carries (`carried`), else the words the row was
    asked for in, else the operator's making or giving of it on the screen, else the row that needs it first (`needed_by`)."""
    if (words := carried or asked_words(events)) is not None:
        return {"kind": TALK, "words": words.text, **({"at": words.at} if words.at else {})}
    given = next((event for event in reversed(events)
                  if event.kind in (EventKind.CREATED, EventKind.ASSIGNEE_CHANGED) and event.writer_kind is WriterKind.HUMAN), None)
    if given is not None:
        return {"kind": GIVEN, "at": given.at}
    return {"kind": NEEDED, "item": needed_by}


def by_answer(item_id: int, words: str, at: str) -> dict[str, Any]:
    """The reason of a row Deck puts in because the operator answered the row `item_id` it waited on."""
    return {"kind": ANSWERED, "item": item_id, "words": words, "at": at}


def by_closed(item_id: int, *, cancelled: bool, at: str) -> dict[str, Any]:
    """The reason of a row Deck puts in because the row `item_id`, of the run and under the same parent, was done or cancelled."""
    return {"kind": AFTER_CANCEL if cancelled else AFTER_DONE, "item": item_id, "at": at}


def form_of(reason: Mapping[str, Any] | None) -> str:
    return str(reason.get("kind") or UNKNOWN) if reason else UNKNOWN


def shown_words(text: str) -> str:
    """The operator's words on one line, without the marks of how they were typed, cut at `SHOWN_WORDS_CHARS`."""
    words = " ".join(without_input_marks(text).split())
    return words if len(words) <= SHOWN_WORDS_CHARS else f"{words[:SHOWN_WORDS_CHARS]}…"


def shown_reason(reason: Mapping[str, Any] | None, run_at: str, title_of: Callable[[int], str | None]) -> dict[str, Any]:
    """`{kind, at, words, item_id, title}` of a row in the run, every key always there. `at` is when the run was pressed, the words were said, the row
    was given or the answer written (None when that was not read); `item_id` and `title` name the row that needs this one first, the row the
    operator answered or the row it follows."""
    form = form_of(reason)
    kept: Mapping[str, Any] = reason or {}
    found: dict[str, Any] = {"kind": form, "at": kept.get("at"), "words": None, "item_id": None, "title": None}
    if form == SCREEN:
        found["at"] = run_at
    elif form in (TALK, ANSWERED):
        found["words"] = shown_words(str(kept.get("words") or ""))
    if form in (NEEDED, ANSWERED, AFTER_DONE, AFTER_CANCEL) and isinstance(number := kept.get("item"), int):
        found["item_id"], found["title"] = number, title_of(number)
    return found
