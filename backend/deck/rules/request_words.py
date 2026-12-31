"""Whether the words a row keeps as asked (`request_text`, which a tab copies) were said by the operator: which part of them stands among what they typed, up to
the time the row was made. A tab writes the words with its own remarks round them, so besides the whole text its lines, the parts joined by ` / `, what stands in
「」 and the parts round an omission are looked for. A short part is too easily found (the name of something on a screen, a word quoted), so only a text that
is a whole utterance is taken whatever its length. Also when words were said. Pure. Used by `doors/request_check.py`, `doors/operator_words.py` and
`rules/run_reason.py`.
"""
from __future__ import annotations

import re
from typing import Sequence

from backend.deck.rules.dates import parse_time

#: The fewest characters (white space not counted) of a part that counts as found inside an utterance.
MIN_PART_CHARS = 10
# The marks of how an input was made, at the head of a text.
_INPUT_MARKS = re.compile(r"^\s*(?:\[(?:voice|aloud)\]\s*)+")
_JOINS = re.compile(r"\n| / ")
_QUOTED = re.compile(r"「([^「」]*)」")
_OMISSION = re.compile(r"…+|\.{3,}")


def said_part(request_text: str, utterances: Sequence[tuple[str, str]], *, until: str) -> str | None:
    """The part of `request_text` that stands in `utterances` (`(time, words)` of what the operator typed) no later than `until`, None when none does. White
    space and the input marks at a head are not compared. An utterance whose time cannot be read is not counted."""
    limit = parse_time(until)
    if limit is None:
        return None
    said = [_bare(words) for at, words in utterances if (moment := parse_time(at)) is not None and moment <= limit]
    for index, part in enumerate(_parts(request_text)):
        wanted = _bare(part)
        if not wanted:
            continue
        is_whole_utterance = index == 0 and wanted in said
        if is_whole_utterance or len(wanted) >= MIN_PART_CHARS and any(wanted in words for words in said):
            return _INPUT_MARKS.sub("", part).strip()
    return None


def said_at(words: str, utterances: Sequence[tuple[str, str]], *, until: str | None = None) -> str | None:
    """When the latest utterance that holds `words` was said, among those no later than `until` (all of them for None). None when none does."""
    wanted = _bare(words)
    limit = parse_time(until) if until is not None else None
    found = [(moment, at) for at, said in utterances
             if wanted and wanted in _bare(said) and (moment := parse_time(at)) is not None and (limit is None or moment <= limit)]
    return max(found)[1] if found else None


def without_input_marks(text: str) -> str:
    """`text` without the marks at its head of how it was typed (`[voice]`, `[aloud]`)."""
    return _INPUT_MARKS.sub("", text).strip()


def _bare(text: str) -> str:
    return "".join(_INPUT_MARKS.sub("", text).split())


def _parts(text: str) -> list[str]:
    """What is looked for, the whole text first."""
    lines = _JOINS.split(text)
    quoted = [inside for line in lines for inside in _QUOTED.findall(line)]
    found = [text, *lines, *quoted]
    return [*found, *(piece for part in found for piece in _OMISSION.split(part))]
