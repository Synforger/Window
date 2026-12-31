"""A stored login about to end is warned about once, from the line Claude Code prints about it
(`tab_stop/expiry_alert.py`, `tab_stop/expiry_judgement.py`). The printed text is given; the push is replaced."""
from __future__ import annotations

from datetime import date, datetime

import pytest

import backend.tab_stop.alert_patrol as alert_patrol
from backend.tab_stop.expiry_alert import tell_expiry
from backend.tab_stop.expiry_judgement import ANY_DAY, BETWEEN, MAY_HAVE_ENDED, SignInEnd, sign_in_end
from backend.tests.async_run import run

# The text of the status command: the line about the end among others. The forms are those of Claude Code's
# documentation and 2.1.358; the days are made up.
BETWEEN_LINE = "Sign-in ends: between 2026-11-20 and 2026-11-23 (2026-11-23T17:04:11.000Z)"
ANY_DAY_LINE = "Sign-in ends: any day now, by 2026-11-23 (2026-11-23T17:04:11.000Z)"
ENDED_LINE = "Sign-in may have ended: between 2026-11-20 and 2026-11-23 (2026-11-23T17:04:11.000Z)"


def status(line: str) -> str:
    return f"Login method: Claude account\n{line}\n" if line else "Login method: API key\n"


@pytest.mark.parametrize("line, end", [
    (BETWEEN_LINE, SignInEnd(BETWEEN, date(2026, 11, 20), date(2026, 11, 23))),
    (ANY_DAY_LINE, SignInEnd(ANY_DAY, None, date(2026, 11, 23))),
    (ENDED_LINE, SignInEnd(MAY_HAVE_ENDED, date(2026, 11, 20), date(2026, 11, 23))),
    ("", None),
])
def test_the_line_about_the_end_is_read(line, end):
    assert sign_in_end(status(line)) == end


@pytest.fixture
def pushed(monkeypatch, isolated_state):
    calls = []

    async def _push(message, title=None, session_id=None, **_kw):
        calls.append(message)
    monkeypatch.setattr(alert_patrol, "broadcast_push", _push)
    return calls


def _tell(day: int, line: str) -> None:
    run(tell_expiry({"personal": status(line)}, datetime(2026, 11, day, 12).timestamp()))


def test_the_operator_is_warned_once_before_the_earlier_day(pushed):
    _tell(16, BETWEEN_LINE)
    assert pushed == []
    for day, line in ((17, BETWEEN_LINE), (18, BETWEEN_LINE), (21, ANY_DAY_LINE), (23, ENDED_LINE), (23, "")):
        _tell(day, line)
    assert pushed == ["個人: 11/20 から切れます。/login してください"]


def test_a_login_signed_in_again_is_warned_about_its_next_end(pushed):
    _tell(18, BETWEEN_LINE)
    _tell(19, "Sign-in ends: between 2026-12-17 and 2026-12-20 (2026-12-20T17:04:11.000Z)")
    _tell(29, "Sign-in ends: any day now, by 2026-12-20 (2026-12-20T17:04:11.000Z)")
    assert pushed == ["個人: 11/20 から切れます。/login してください", "個人: いつ切れてもおかしくありません。/login してください"]


# Two accounts of one login: each keeps its own stored sign-in, so each ends on its own day.
LATER = "Sign-in ends: between 2026-11-20 and 2026-11-23 (2026-11-23T17:04:11.000Z)"
SOONER = "Sign-in ends: between 2026-11-19 and 2026-11-22 (2026-11-22T17:04:11.000Z)"
RENEWED = "Sign-in ends: between 2026-12-17 and 2026-12-20 (2026-12-20T17:04:11.000Z)"


@pytest.fixture
def one_login(monkeypatch):
    monkeypatch.setattr("backend.tab_stop.expiry_alert.read_logins", lambda: {"personal": "one", "work": "one"})
    monkeypatch.setattr("backend.tab_stop.expiry_alert.account_name", lambda account: account)


def _tell_both(day: int, personal: str, work: str, *, first: str = "personal") -> None:
    lines = {"personal": status(personal), "work": status(work)}
    order = sorted(lines, key=lambda account: account != first)
    run(tell_expiry({account: lines[account] for account in order}, datetime(2026, 11, day, 12).timestamp()))


@pytest.mark.parametrize("first", ["personal", "work"])
def test_the_account_of_a_login_that_ends_first_is_named_once(pushed, one_login, first):
    for day in (18, 19):
        _tell_both(day, LATER, SOONER, first=first)
    assert pushed == ["work: 11/19 から切れます。/login してください"]


def test_an_end_that_may_be_past_counts_as_sooner_than_a_day(pushed, one_login):
    _tell_both(18, SOONER, ENDED_LINE)
    assert pushed == ["work: いつ切れてもおかしくありません。/login してください"]


@pytest.mark.parametrize("other", [LATER, SOONER])
def test_the_other_account_is_warned_about_after_the_sooner_one_is_signed_in_again(pushed, one_login, other):
    _tell_both(18, other, SOONER, first="work")
    _tell_both(19, other, RENEWED, first="work")
    assert [body.split(":")[0] for body in pushed] == ["work", "personal"]


def test_the_same_end_of_two_accounts_is_told_once(pushed, one_login):
    _tell_both(18, LATER, LATER)
    run(tell_expiry({"work": status(LATER)}, datetime(2026, 11, 19, 12).timestamp()))
    assert pushed == ["personal: 11/20 から切れます。/login してください"]
