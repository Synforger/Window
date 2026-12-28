"""The description of an event as plain text: tags taken out, entities read, line breaks kept; and the way back."""
from __future__ import annotations

import pytest

from backend.google_calendar.plain_text import has_format, html_of, plain_text_of


@pytest.mark.parametrize("given, expected", [
    ("plain\nlines stay\n\n\nbut not three", "plain\nlines stay\n\nbut not three"),
    ("a &amp; b &lt;c&gt;", "a & b <c>"),
    ("one<br>two<br/>three", "one\ntwo\nthree"),
    ("<p>first</p><p>second</p>", "first\nsecond"),
    ("one<br><br>two", "one\n\ntwo"),
    ('see <a href="https://example.com/x">the page</a> now', "see the page now"),
    ("<ul><li>apples</li><li>pears</li></ul>", "・apples\n・pears"),
    ("  \r\n padded \r\n  ", "padded"),
    ("日本語 <b>太字</b>&nbsp;です", "日本語 太字\xa0です"),
    ("", ""),
])
def test_tags_go_entities_are_read_and_line_breaks_stay(given: str, expected: str) -> None:
    assert plain_text_of(given) == expected


@pytest.mark.parametrize("typed", ["plain text\nwith AT&T", "a < b and c > d", "<b>not bold</b>", "&amp; as typed", ""])
def test_a_description_written_from_plain_text_reads_back_as_it_was(typed: str) -> None:
    assert plain_text_of(html_of(typed)) == typed


def test_a_description_has_format_when_it_holds_more_than_line_breaks() -> None:
    assert not has_format("one<br>two<BR />three") and not has_format("a < b")
    assert has_format("<p>one</p>") and has_format('<a href="https://example.com">x</a>')
