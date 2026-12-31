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


def test_accounts_of_one_login_are_warned_about_once(pushed, monkeypatch):
    monkeypatch.setattr("backend.tab_stop.expiry_alert.read_logins", lambda: {"personal": "one", "work": "one"})
    now = datetime(2026, 11, 18, 12).timestamp()
    assert run(tell_expiry({"personal": status(BETWEEN_LINE), "work": status(BETWEEN_LINE)}, now)) == ["work"]
    assert len(pushed) == 1
