"""What the client puts around words the operator types, and the one place that takes it off again where those words are
read (`own_words`):

- the line that names the Deck row whose screen the words were written on (`with_row_line`), which the guard reads too;
- the head "Talk ›" writes into the input of a conversation (`frontend/src/features/deck/talkPrefill.js`), which holds a
  title that a tab wrote;
- the line of a message sent from VS Code (`ide/ide_line.py`).

Used by `jsonl/jsonl_predicates.py` (`operator_words_in`), `deck/doors/talk_delivery.py`, `terminal/first_message.py`,
`jsonl/routes.py` and `voice_call/rules.py`. Pure; every text is one whose marks of a paste are already taken off.
"""
from __future__ import annotations

import re

from backend.ide.ide_line import COMMAND_HEADS, without_ide_line

# A contract with the guard, which reads the same line: the name of the book and the number of the row.
_ROW_LINE = re.compile(r"\[Deck の行の画面から [^\n]+#[0-9]+\]")

# The head of "Talk ›" in the screen's two languages (`deck.talk_prefill_*` of `frontend/src/i18n`; a test fails when one
# of them is not taken off). The screen keeps the closing of a head out of the title, so the first closing ends the head.
_TALK_HEAD = re.compile(
    r"^((?:\[(?:voice|aloud)\][ \t]*)*)"
    r"(?:(?:(?:行|問い|済んだ|やる事|提案|変更)『[^\n]*?』|『[^\n]*?』の答え)について: ?"
    r"|About (?:the (?:row|question|proposal|changes|thing to do|thing that was done|answer to)) '[^\n]*?': ?)")


def with_row_line(words: str, book: str, item_id: int) -> str:
    """`words` written on the screen of the row `item_id` of the book `book`, as they are typed into a tab: with a line
    of their own that names the row, at their end. Words that begin like a command get it at their head instead, so that
    what was written about a row is never run."""
    words = words.strip()
    line = f"[Deck の行の画面から {book}#{item_id}]"
    return f"{line}\n{words}" if words.startswith(COMMAND_HEADS) else f"{words}\n{line}"


def is_from_row_screen(text: str) -> bool:
    """Whether one of the lines of `text` is the line that names a row, and nothing else."""
    return any(_ROW_LINE.fullmatch(line.strip()) for line in text.splitlines())


def without_row_line(text: str) -> str:
    """`text` without the lines that name a row; a text that holds none is returned as it is."""
    if not is_from_row_screen(text):
        return text
    return "\n".join(line for line in text.splitlines() if not _ROW_LINE.fullmatch(line.strip())).strip()


def own_words(typed: str) -> str:
    """What of `typed` the operator wrote themselves, "" when the client wrote all of it."""
    words = without_ide_line(without_row_line(typed))
    return _TALK_HEAD.sub(r"\1", words, count=1).strip()
