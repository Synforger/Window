"""What the operator last said about a row: their own sentence with a decision or their answer, the answer a tab wrote on their words, and the words they sent
about the row. Not the words another write of a tab rests on, nothing from before the row was made, and not the words that put rows back to provisional together."""
from __future__ import annotations

from backend.deck.event import Event
from backend.deck.rules.last_touch import newest_touch, row_touch
from backend.deck.vocabulary import EventKind, WriterKind


def line(at: str, kind: EventKind, writer: WriterKind, **payload) -> Event:
    return Event(1, 1, f"2026-12-{at}:00+09:00", writer, "operator" if writer is WriterKind.HUMAN else "tab-alpha", kind, payload)


MADE = "2026-12-01T09:00:00+09:00"


def test_a_record_with_no_line_of_the_operators_has_no_touch() -> None:
    assert row_touch([], MADE) is None
    assert row_touch([line("10T09:00", EventKind.CREATED, WriterKind.TAB, title="x"), line("11T09:00", EventKind.STATE_CHANGED, WriterKind.HUMAN, to="done")], MADE) is None


def test_a_decision_sentence_and_an_answer_are_each_a_touch_and_the_newest_wins() -> None:
    noted = line("11T09:00", EventKind.NOTED, WriterKind.HUMAN, decision="passed", note="yes, but small")
    assert row_touch([noted], MADE) == {"at": "2026-12-11T09:00:00+09:00", "words": "yes, but small"}
    answered = line("12T09:00", EventKind.ANSWERED, WriterKind.HUMAN, answer={"from": None, "to": "A, please"})
    empty = line("13T09:00", EventKind.NOTED, WriterKind.HUMAN, note="  ")
    assert row_touch([noted, answered, empty], MADE) == {"at": "2026-12-12T09:00:00+09:00", "words": "A, please"}
    assert newest_touch([None, row_touch([answered], MADE), row_touch([noted], MADE)])["words"] == "A, please"
    assert newest_touch([None]) is None


def test_a_tab_that_wrote_an_answer_on_their_words_is_read_by_the_words_and_not_by_its_own_sentence() -> None:
    answered = line("12T09:00", EventKind.ANSWERED, WriterKind.TAB, answer={"from": None, "to": "tab's paraphrase"}, operator_said="the operator's own words")
    assert row_touch([answered], MADE)["words"] == "the operator's own words"
    assert row_touch([line("12T09:00", EventKind.ANSWERED, WriterKind.TAB, answer={"from": None, "to": "tab's paraphrase"})], MADE) is None


def test_a_rows_touch_is_of_the_lines_written_after_it_was_made_and_not_of_the_words_that_put_rows_back() -> None:
    made = "2026-12-11T09:00:00+09:00"
    before = line("10T09:00", EventKind.NOTED, WriterKind.HUMAN, note="before the row was there")
    creation = line("11T09:00", EventKind.CREATED, WriterKind.TAB, title="x", operator_said="make me a task")
    put_back = line("13T09:00", EventKind.STATE_CHANGED, WriterKind.TAB, back_to_provisional=True, operator_said="put them all back", to="provisional")
    assert row_touch([before, creation, put_back], made) is None
    noted = line("12T09:00", EventKind.NOTED, WriterKind.HUMAN, note="about this one")
    assert row_touch([before, creation, noted, put_back], made) == {"at": "2026-12-12T09:00:00+09:00", "words": "about this one"}


def test_the_words_a_tab_wrote_on_are_not_a_touch_of_the_row_unless_they_answer_it() -> None:
    """The words a write rests on are the last thing the operator typed in the tab, which may be about anything else."""
    made = "2026-12-10T09:00:00+09:00"
    other_matter = line("11T09:00", EventKind.STATE_CHANGED, WriterKind.TAB, to="doing", operator_said="why does the push take nine minutes")
    assert row_touch([other_matter], made) is None
    answered = line("12T09:00", EventKind.ANSWERED, WriterKind.TAB, answer={"to": "tab's paraphrase"}, operator_said="the small one")
    assert row_touch([other_matter, answered], made)["words"] == "the small one"


def test_the_words_sent_about_the_row_are_a_touch_of_it() -> None:
    made = "2026-12-10T09:00:00+09:00"
    noted = line("11T09:00", EventKind.NOTED, WriterKind.HUMAN, note="older")
    sent = [("2026-12-09T09:00:00+09:00", "before the row was there"), ("2026-12-12T09:00:00+09:00", "what is this one")]
    assert row_touch([noted], made, sent) == {"at": "2026-12-12T09:00:00+09:00", "words": "what is this one"}
    assert row_touch([], made, sent[:1]) is None
