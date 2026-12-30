"""Whether the words a row keeps as asked were said by the operator: the utterance copied as it was, utterances joined, a quote among the tab's own remarks and a
quote cut short are found; a sentence nobody said, a short quote and what was said after the row was made are not."""
from __future__ import annotations

import pytest

from backend.deck.rules.request_words import said_part

BEFORE, MADE, AFTER = "2026-12-01T09:00:00Z", "2026-12-01T10:00:00+00:00", "2026-12-01T11:00:00Z"
SAID = [(BEFORE, "[voice] 物置の棚を週末までに片付けておいて"), (BEFORE, "鍵は玄関の右の箱に戻すようにして"), (BEFORE, "[aloud] はい"), (AFTER, "庭の水やりは朝のうちに済ませてほしい")]


@pytest.mark.parametrize(("request_text", "found"), [
    ("物置の棚を週末までに片付けておいて", "物置の棚を週末までに片付けておいて"),
    ("[voice] 物置の棚を 週末までに\n片付けておいて", "物置の棚を 週末までに\n片付けておいて"),
    ("はい", "はい"),
    ("裏の戸を直す件 / 鍵は玄関の右の箱に戻すようにして", "鍵は玄関の右の箱に戻すようにして"),
    ("朝の話で「棚を週末までに片付けて」と言われたので起こした行", "棚を週末までに片付けて"),
    ("物置の棚を…玄関の右の箱に戻すようにして", "玄関の右の箱に戻すようにして"),
], ids=["whole", "marks-and-spaces", "short-whole-utterance", "joined", "quoted", "cut-short"])
def test_what_the_operator_said_is_found(request_text, found) -> None:
    assert said_part(request_text, SAID, until=MADE) == found


@pytest.mark.parametrize("request_text", ["屋根の雨どいを来週のうちに掃除しておいて", "画面の「右の箱」を直した記録", "庭の水やりは朝のうちに済ませてほしい", "はい、そうします", ""],
                         ids=["never-said", "short-quote", "said-later", "short-part", "blank"])
def test_what_the_operator_did_not_say_by_then_is_not_found(request_text) -> None:
    assert said_part(request_text, SAID, until=MADE) is None


def test_an_utterance_or_a_row_with_no_readable_time_counts_nothing() -> None:
    words = "物置の棚を週末までに片付けておいて"
    assert said_part(words, [("", words)], until=MADE) is None
    assert said_part(words, [(BEFORE, words)], until="yesterday") is None
