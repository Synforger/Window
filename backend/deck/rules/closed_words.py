"""What the notice of an ended wait says of the rows that were waited for: the head of the first paragraph of the proof of a done row and of the
reason of a cancelled one, so that a row closed by sending its work back is not read as passed. The operator's own words are never said, only that
there are some: the tab reads them with `tabs deck show`. Pure: it takes the rows, the lines and the records, and says which words and how they read.
Who may be told is `doors/closed_words_door.py`'s. Used by `service/closed_words_service.py`, `doors/notice_sender.py` and `doors/notice_relay/`.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Sequence

from backend.deck.event import Event
from backend.deck.item import Item
from backend.deck.link import Link
from backend.deck.rules.run_state import RELEASED_KEY
from backend.deck.rules.thresholds import CLOSED_WORDS_MAX
from backend.deck.vocabulary import CLOSED_STATES, EventKind, LinkKind, State, WriterKind

#: What starts a line that an older row keeps in its proof of the operator's own words.
SAID_PREFIX = "operator said: "
#: What the words of a row start with when it was closed by sending its work back.
SENT_BACK = "差し戻す"
#: What to do when the words say not to go on: a row of the run cannot be put to wait (`rules/state_moves.py`), but it may need another row first.
NOT_TO_GO_ON = "進めない中身なら始めずに、 直す仕事の行を先に要る行として結ぶか (`tabs deck link <番号> depends <直す行>`)、 `tabs deck ask` で操作者に問うてください"
#: What is said of a row whose words are the operator's.
OPERATOR_WROTE = "操作者が言葉を書いています。 先に {show} で読み、 " + NOT_TO_GO_ON
#: What stands before the start of a row that waited for work that was sent back.
READ_SENT_BACK = "先に上の {rows} の言葉を読み、 " + NOT_TO_GO_ON
_EMPTY_LINE = re.compile(r"\n\s*\n")


@dataclass(frozen=True, slots=True)
class ClosedWords:
    """What is said of the closed row `item_id`: whether it is done (else cancelled) and the head of its words. `words` is None when they are, or may
    be, the operator's: then only that there are words is said. `cut` says that `words` is not the whole paragraph."""

    item_id: int
    done: bool
    words: str | None
    cut: bool = False

    def as_json(self) -> dict[str, object]:
        return asdict(self)


def from_json(raw: object) -> ClosedWords | None:
    """The words `as_json` wrote, or None for anything of another form."""
    if not isinstance(raw, dict):
        return None
    item_id, done, words, cut = (raw.get(name) for name in ("item_id", "done", "words", "cut"))
    if type(item_id) is not int or type(done) is not bool or type(cut) is not bool or not (words is None or isinstance(words, str)):
        return None
    return ClosedWords(item_id, done, words, cut)


def waited_for(waiting_id: int, links: Sequence[Link], record: Sequence[Event], *, released: bool) -> list[int]:
    """The rows that the row `waiting_id` waited for: those of its `depends` lines; for a row with no line whose wait Deck took off (`released`), those
    its `record` says ended the wait."""
    needed = [link.other_id for link in links if link.kind is LinkKind.DEPENDS and link.item_id == waiting_id and link.other_id is not None]
    if needed or not released:
        return needed
    line = next((one for one in reversed(record) if RELEASED_KEY in one.payload), None)
    return list(line.payload[RELEASED_KEY]) if line is not None else []


def of_row(row: Item, record: Sequence[Event]) -> ClosedWords | None:
    """What is said of `row` as it is now: None while it is open (also one opened again) and for one closed with no words."""
    if row.state not in CLOSED_STATES:
        return None
    done = row.state is State.DONE
    field = "done_evidence" if done else "cancel_reason"
    value = getattr(row, field) or ""
    paragraph = _EMPTY_LINE.split(value.strip(), maxsplit=1)[0].rstrip()
    if not paragraph:
        return None
    if _may_be_the_operators(field, value, record) or any(line.startswith(SAID_PREFIX) for line in paragraph.splitlines()):
        return ClosedWords(row.id or 0, done, None)
    return ClosedWords(row.id or 0, done, paragraph[:CLOSED_WORDS_MAX], len(paragraph) > CLOSED_WORDS_MAX)


def section(closed: Sequence[ClosedWords], book: str) -> str:
    """The lines that say `closed` in a notice of the book `book`, each row from a line of its own and the whole ending in a line break."""
    said = []
    for one in closed:
        head = f"#{one.item_id} は{'済' if one.done else '取りやめ'}です。 "
        show = f"`tabs deck show {one.item_id} --book {book}`"
        if one.words is None:
            said.append(f"{head}{OPERATOR_WROTE.format(show=show)}。\n")
            continue
        rest = f" (長いので頭だけです。 続きは {show})" if one.cut else ""
        quoted = "".join(f"> {line}\n" for line in one.words.splitlines())
        said.append(f"{head}{'証拠' if one.done else '理由'}の 1 段目{rest}:\n{quoted}")
    return "".join(said)


def read_first(closed: Sequence[ClosedWords]) -> str | None:
    """What to say before the start of a row when a row it waited for sent its work back, None when none did."""
    sent_back = [f"#{one.item_id}" for one in closed if one.words is not None and one.words.startswith(SENT_BACK)]
    return READ_SENT_BACK.format(rows="、 ".join(sent_back)) if sent_back else None


def _may_be_the_operators(field: str, value: str, record: Sequence[Event]) -> bool:
    """Whether the line of `record` that last wrote `value` into `field` is the operator's; also True when no line can be told to have written it."""
    for line in reversed(record):
        change = line.payload.get(field)
        if isinstance(change, dict) and "to" in change:
            written = change["to"]
        elif field == "cancel_reason" and line.kind is EventKind.STATE_CHANGED and line.payload.get("to") == State.CANCELLED.value and "reason" in line.payload:
            written = line.payload["reason"]
        elif line.kind is EventKind.CREATED:
            written = value  # a row made closed: what nothing wrote later is what it was made with
        else:
            continue
        return written != value or line.writer_kind is WriterKind.HUMAN
    return True
