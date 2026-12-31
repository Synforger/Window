"""Whether a tab a lapsed login stopped is told to carry on (`error_resume/login_judgement.py`): one case for each row
of the table of the login being back and of the message's conditions, and the child watch's silence."""
from __future__ import annotations

from dataclasses import replace

import pytest

from backend._common.state import LoginResumeMark
from backend.error_resume.error_judgement import UNTAKEN_SEC
from backend.error_resume.login_judgement import (
    MAX_AGE_SEC, NONE, SEND, WAIT, FolderLogin, TabState, is_target, judge, met_login_again, waits_for_login,
)
from backend.sleep.record_facts import ErrorStop

NOW = 1_000_000.0
STOP = ErrorStop(uuid="e1", at=NOW - 600, error="authentication_failed", cause="", words="Please run /login")
BACK = FolderLogin(True, NOW + 86400)
FOLDER = "/folder/a"
TAB = TabState(account="a")


def mark(**changes) -> LoginResumeMark:
    return replace(LoginResumeMark(stop="e0", expires_at=BACK.expires_at, folder=FOLDER, at=NOW - 60), **changes)


def answer(*, stop=STOP, tab=TAB, login=BACK, sent=None, folder_sent=()) -> str:
    return judge(stop=stop, tab=tab, login=login, folder=FOLDER, sent=sent, folder_sent=folder_sent, now=NOW)


def test_a_tab_is_told_once_its_folder_is_signed_in_again():
    assert answer() == SEND


@pytest.mark.parametrize("login", [
    None,                                       # the command said nothing
    FolderLogin(False, NOW + 86400),            # not signed in
    FolderLogin(True, None),                    # no end of the login in the answer
    FolderLogin(True, STOP.at - 1),             # the sign-in that lapsed
    FolderLogin(True, NOW - 1),                 # ends before now
])
def test_nothing_is_done_while_the_login_is_not_known_to_be_back(login):
    assert answer(login=login) == NONE


def test_nothing_is_typed_on_a_sign_in_a_tab_met_the_login_error_on_again():
    assert answer(folder_sent=[(mark(failed=True), None)]) == NONE
    assert answer(folder_sent=[(mark(failed=True, expires_at=NOW + 5), NOW)]) == SEND      # another sign-in
    assert met_login_again(mark(), [NOW - 61, NOW - 59]) is True
    assert met_login_again(mark(), [NOW - 61]) is False


def test_an_account_at_its_line_or_not_known_is_not_typed_to():
    assert answer(tab=replace(TAB, account=None)) == NONE


def test_a_stop_that_is_gone_is_not_answered():
    assert answer(stop=None) == NONE


@pytest.mark.parametrize("changes", [{"busy": True}, {"typing": True}])
def test_a_tab_in_the_middle_of_something_is_left_to_the_next_look(changes):
    assert answer(tab=replace(TAB, **changes)) == WAIT


@pytest.mark.parametrize("changes", [{"held": True}, {"owes_other": True}, {"reported": True}, {"takes_asks": True}])
def test_a_tab_that_is_another_s_or_needs_nothing_is_not_told(changes):
    assert answer(tab=replace(TAB, **changes)) == NONE


@pytest.mark.parametrize("error", ["billing_error", "oauth_org_not_allowed", "account_on_hold", "server_error",
                                   "cloud_credential_error", "model_not_found", "max_output_tokens"])
def test_only_the_login_error_is_answered(error):
    assert answer(stop=replace(STOP, error=error)) == NONE


def test_a_stop_older_than_a_day_is_not_answered():
    assert answer(stop=replace(STOP, at=NOW - MAX_AGE_SEC)) == SEND
    assert answer(stop=replace(STOP, at=NOW - MAX_AGE_SEC - 1)) == NONE
    assert is_target(replace(STOP, at=NOW - MAX_AGE_SEC - 1), TAB, NOW) is False


def test_one_sign_in_is_typed_to_a_tab_once():
    assert answer(sent=mark(at=NOW - 3600)) == NONE
    assert answer(sent=mark(at=NOW - 3600, expires_at=BACK.expires_at - 100)) == SEND
    assert answer(sent=mark(at=NOW - 3600, folder="/folder/b")) == SEND


def test_the_folder_waits_for_the_message_just_typed_to_be_answered():
    just = mark(at=NOW - 30)
    assert answer(folder_sent=[(just, None)]) == WAIT
    assert answer(folder_sent=[(just, just.at - 100)]) == WAIT             # its newest answer is from before
    assert answer(folder_sent=[(just, just.at + 1)]) == SEND
    assert answer(folder_sent=[(mark(at=NOW - UNTAKEN_SEC), None)]) == SEND


def test_the_child_watch_is_silent_while_a_child_may_still_be_carried_on():
    old = replace(STOP, at=NOW - MAX_AGE_SEC - 1)
    assert waits_for_login(STOP, None, NOW) is True
    assert waits_for_login(old, None, NOW) is False
    assert waits_for_login(old, mark(stop=old.uuid, at=NOW - 10), NOW) is True
    assert waits_for_login(old, mark(stop=old.uuid, at=NOW - UNTAKEN_SEC), NOW) is False
    assert waits_for_login(replace(STOP, error="billing_error"), None, NOW) is False
    assert waits_for_login(None, None, NOW) is False
