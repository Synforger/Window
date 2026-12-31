"""Words read as a request by their form, so that `tabs deck run` rests a row on a request and not on a complaint or a question; a doubtful sentence passes."""
from __future__ import annotations

import pytest

from backend.deck.rules.asking_forms import reads_as_a_request


@pytest.mark.parametrize("words", [
    "全部やれと言ったはずだ", "いい加減直せや途中で止まるの", "話してから設計しろほかの人と。", "とにかく早く治せ", "どれくらいかかるのかも測っとけ",
    "もうやめてほしいこういうの", "[voice] これ直して", "調べてよ", "はい", "はい、それで", "お願いします", "保存のボタンをつけろ", "進めて",
    "go ahead", "put it in", "Fix the preset button.", "yes",
])
def test_words_that_ask_read_as_a_request(words) -> None:
    assert reads_as_a_request(words)


@pytest.mark.parametrize("words", [
    "どうしてその要らない検査の設定がそもそも存在してしまうのか", "話した後になんか急に動き出す。これは何なんだ。", "これは直せるの？",
    "むしろ面白い", "どうしよう", "してはいけないのでは", "話しているのはそれじゃない", "why does it start by itself?", "",
])
def test_a_complaint_or_a_question_does_not_read_as_a_request(words) -> None:
    assert not reads_as_a_request(words)
