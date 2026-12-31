"""When and in what words the operator last spoke about a row. Only words that are about that row count: what they wrote on it themselves (a sentence with a
decision, their answer), the answer to its question that a tab wrote on their words, and the words they sent about it from its sheet or its conversation.
The words a tab's other writes rest on are not counted: they are the last thing typed in that tab, which may be about anything. Nor is anything said before
the row was made, the line that made it, or words that put rows back to provisional together.
Pure over the lines of the record and the words sent. Used by `doors/your_turn.py`, which tells the screen of each row and each proposal what was said last.
"""
from __future__ import annotations

from typing import Any, Iterable, Sequence

from backend.deck.event import Event
from backend.deck.rules.dates import parse_time
from backend.deck.vocabulary import EventKind, WriterKind


def _words_of(event: Event) -> str:
    """What the operator said about the row in the line `event`: empty when the line is not about it in their words or holds none."""
    if event.writer_kind is not WriterKind.HUMAN and event.kind is not EventKind.ANSWERED:
        return ""
    said = event.payload.get("operator_said")
    if isinstance(said, str) and said.strip():
        return said.strip()
    if event.writer_kind is not WriterKind.HUMAN:
        return ""
    note = event.payload.get("note")
    if isinstance(note, str) and note.strip():
        return note.strip()
    answer = event.payload.get("answer") if event.kind is EventKind.ANSWERED else None
    spoken = answer.get("to") if isinstance(answer, dict) else None
    return spoken.strip() if isinstance(spoken, str) else ""


def newest_touch(touches: Iterable[dict[str, Any] | None]) -> dict[str, Any] | None:
    """The newest of `touches` (`{at, words}`), None when there is none."""
    found = [(stamp, touch) for touch in touches if touch and (stamp := parse_time(touch["at"])) is not None]
    return max(found, key=lambda one: one[0])[1] if found else None


def row_touch(record: Sequence[Event], made_at: str, sent: Sequence[tuple[str, str]] = ()) -> dict[str, Any] | None:
    """`{at, words}` of the newest thing the operator said about one row since it was made at `made_at`, from the row's own `record` and the words `sent`
    about it (`(time, words)`); None when they said nothing."""
    made = parse_time(made_at)

    def is_since_made(at: str) -> bool:
        stamp = parse_time(at)
        return made is None or stamp is None or stamp >= made

    touches: list[dict[str, Any]] = [{"at": at, "words": words.strip()} for at, words in sent if words.strip() and is_since_made(at)]
    for event in record:
        if event.kind is EventKind.CREATED or event.payload.get("back_to_provisional") or not is_since_made(event.at):
            continue
        if words := _words_of(event):
            touches.append({"at": event.at, "words": words})
    return newest_touch(touches)
