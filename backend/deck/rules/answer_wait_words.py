"""Whether the reason of a row held back reads as a wait for the operator's answer. The words are the lines of `answer_wait_words.txt` (the file is the truth;
nothing here names one). A reason reads so when it names the operator and holds a word of an answer, or, naming nobody, says that an answer is waited for while the
row names no one else and needs no open row. A doubtful sentence passes. Pure over the text, reading the file once. Used by `rules/question_place.py`.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from backend.deck.rules.required_fields import is_blank
from backend.deck.vocabulary import OPERATOR

WORDS_FILE = Path(__file__).with_name("answer_wait_words.txt")
# How many characters may stand between a word of an answer and the word of waiting that follows it, within one sentence.
NEAR_CHARACTERS = 8
SENTENCE_ENDS = "。.!?！？\n"


def _alternatives(words: list[str]) -> str:
    """The words as one group of a pattern; an English word matches only as a whole word."""
    return "(?:" + "|".join(rf"(?<![a-z]){word}(?![a-z])" if word.isascii() else re.escape(word) for word in words) + ")"


@lru_cache(maxsize=1)
def _patterns() -> tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str]]:
    """The patterns of: a word for the operator, a word of an answer, and a word of an answer with a word of waiting shortly after it."""
    words: dict[str, list[str]] = {}
    heading = ""
    for line in (raw.strip() for raw in WORDS_FILE.read_text(encoding="utf-8").splitlines()):
        if line.startswith("["):
            heading = line.strip("[]")
        elif line and not line.startswith("#"):
            words.setdefault(heading, []).append(line.casefold())
    answer = _alternatives(words["answer"])
    between = f"[^{re.escape(SENTENCE_ENDS)}]{{0,{NEAR_CHARACTERS}}}"
    return (re.compile(_alternatives(words["operator"])), re.compile(answer),
            re.compile(answer + between + _alternatives(words["wait"])))


def reads_as_waiting_for_operator(reason: str, *, waiting_on: str | None, needs_open_row: bool) -> bool:
    """Whether `reason` says that the row waits for the operator's answer. `waiting_on` is whom the row names, and `needs_open_row` says that a `depends` line
    of the row is not met: either one says whose answer is meant when the reason does not name the operator."""
    operator, answer, awaited = _patterns()
    text = reason.casefold()
    if operator.search(text):
        return answer.search(text) is not None
    names_another = not is_blank(waiting_on) and (waiting_on or "").strip().lower() != OPERATOR
    return not names_another and not needs_open_row and awaited.search(text) is not None
