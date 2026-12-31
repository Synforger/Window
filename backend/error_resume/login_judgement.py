"""Whether the client tells a tab that a lapsed login stopped to carry on, now that the login is back. Pure: it takes the
error the tab stands at, what its account's folder says about the login, the state of the tab, the messages already
typed and the time; it reads no file, no process and no state.

The login is the config folder's (`CLAUDE_CONFIG_DIR`), since Claude Code keeps one sign-in per folder. It is back when
the folder is signed in and the sign-in ends after the error row and after now. A sign-in that was revoked says so too
(its end stays ahead), so a value the client typed a message on, after which a tab of the folder met the login error
again, is not typed on a second time.

The answers:
- `SEND`: type the message to carry on now.
- `WAIT`: the message is due, but the tab is in the middle of something, or one just typed on this sign-in has not been
          answered yet.
- `NONE`: nothing to do as things stand.

Used by `login_sensors.py`, `login_patrol.py`, the child watch (`child_watch/watch_sensors.py`) and the limit resume
(`limit_resume/resume_patrol.py`).
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from backend._common.state import LoginResumeMark
from backend.error_resume.error_judgement import UNTAKEN_SEC
from backend.sleep.record_facts import ErrorStop
from backend.tab_stop.stop_kinds import LOGIN, kind_of_error

NONE = "none"
WAIT = "wait"
SEND = "send"

# A stop older than this is not carried on. A day, so that a login lapsed at night and renewed in the morning counts.
MAX_AGE_SEC = 24 * 60 * 60


@dataclass(frozen=True)
class FolderLogin:
    """What `claude auth status` says of one config folder: whether it is signed in, and when that sign-in ends (unix
    seconds; None when the answer does not say)."""
    logged_in: bool
    expires_at: float | None = None


@dataclass(frozen=True)
class TabState:
    """How a tab stands. `takes_asks` is a tab set up for a program to ask, `reported` a child that reported its work
    done, `held` a tab the account hold stopped, `owes_other` whether another message to carry on is owed to it or kept
    for it. `account` is the account it would answer on if it were typed to now, None when that account is at its line or
    not known to be clear. `busy` is an answer under way, a permission window or a voice call, and `typing` words in its
    input box (or a box that could not be read)."""
    takes_asks: bool = False
    reported: bool = False
    held: bool = False
    owes_other: bool = False
    account: str | None = None
    busy: bool = False
    typing: bool = False


def is_login_stop(stop: ErrorStop | None) -> bool:
    """Whether the error a conversation ends in is that of a lapsed or missing sign-in."""
    return stop is not None and kind_of_error(stop.error) == LOGIN


def is_target(stop: ErrorStop | None, tab: TabState, now: float) -> bool:
    """Whether the tab's stop is one the login resume may carry on at all, whatever the login says now."""
    if not is_login_stop(stop) or now - stop.at > MAX_AGE_SEC:
        return False
    return not (tab.takes_asks or tab.reported or tab.held or tab.owes_other)


def has_come_back(login: FolderLogin | None, stop: ErrorStop, now: float) -> bool:
    """Whether the folder is signed in again since the stop. Not known counts as not back."""
    if login is None or not login.logged_in or login.expires_at is None:
        return False
    return login.expires_at > stop.at and login.expires_at > now


def met_login_again(sent: LoginResumeMark, stop_times: Iterable[float]) -> bool:
    """Whether a tab of the folder stopped on the login error after the message `sent` was typed. `stop_times` are the
    times of the login stops that stand in that folder."""
    return any(at > sent.at for at in stop_times)


def judge(*, stop: ErrorStop | None, tab: TabState, login: FolderLogin | None, folder: str,
          sent: LoginResumeMark | None, folder_sent: Iterable[tuple[LoginResumeMark, float | None]],
          now: float) -> str:
    """What to do about the tab. `login` and `folder` are those of the account it would answer on, `sent` the client's
    last such message to this tab, and `folder_sent` the last one to each tab of the folder, with when the newest turn
    that tab got an answer on began."""
    if not is_target(stop, tab, now) or tab.account is None or not has_come_back(login, stop, now):
        return NONE
    same_login = [(mark, answered_at) for mark, answered_at in folder_sent if mark.expires_at == login.expires_at]
    if any(mark.failed for mark, _answered_at in same_login):
        return NONE
    if sent is not None and sent.folder == folder and sent.expires_at == login.expires_at:
        return NONE             # one message to a tab for one sign-in
    if tab.busy or tab.typing:
        return WAIT
    if any(now - mark.at < UNTAKEN_SEC and (answered_at is None or answered_at < mark.at)
           for mark, answered_at in same_login):
        return WAIT             # whether this sign-in works is not shown yet
    return SEND


def waits_for_login(stop: ErrorStop | None, sent: LoginResumeMark | None, now: float) -> bool:
    """Whether a tab that stands at `stop` is the login resume's: it may still be carried on, or was a moment ago. The
    child watch and the limit resume leave such a tab alone."""
    if not is_login_stop(stop):
        return False
    if now - stop.at <= MAX_AGE_SEC:
        return True
    return sent is not None and sent.stop == stop.uuid and now - sent.at < UNTAKEN_SEC
