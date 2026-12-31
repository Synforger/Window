"""The messages the client types into a tab to ask it to carry on, after a passing API error ended its turn or after a
lapsed login came back, and the words of the push that tells the operator the client gave up. The first line of a
message is the one the client's own notices begin with, so a reader can tell the operator did not type it; the words of
an error came from the API or a gateway, so they are made harmless before they go inside.

Used by `error_patrol.py` and `login_patrol.py`.
"""
from __future__ import annotations

from backend.jsonl.jsonl_predicates import API_ERROR_RESUME_TAG as TAG
from backend.jsonl.jsonl_predicates import CLIENT_NOTICE_OPENING as OPENING
from backend.jsonl.jsonl_predicates import client_envelope, plain_text
from backend.sleep.record_facts import ErrorStop

LOGIN_RESUME_TAG = "login-resume"
# Read by the tab and by the operator, who reads Japanese.
LOGIN_RESUME_WORDS = ("ログインが戻りました。止まった所から続けてください。"
                      "もう要らない仕事なら、そう 1 行で返して終えてください")


def resume_envelope(stop: ErrorStop, streak: int) -> str:
    """The message that asks the tab to carry on after the API error `stop`; `streak` is how many such messages in a
    row already met an error."""
    words = plain_text(stop.words) or "(no words)"
    body = (f"Your last turn ended on an API error, so what you wrote before it may be incomplete. "
            f"Carry on from where it stopped.\n"
            f"> {words}")
    return client_envelope(OPENING, TAG, body, {"error": stop.error, "cause": stop.cause, "streak": streak})


def login_resume_envelope(stop: ErrorStop) -> str:
    """The message that asks the tab to carry on now that the login whose error `stop` stopped it is back."""
    return client_envelope(OPENING, LOGIN_RESUME_TAG, LOGIN_RESUME_WORDS, {"error": stop.error})


def gave_up_words(stop: ErrorStop, sent_count: int) -> str:
    """The body of the push that tells the operator the client stopped carrying the tab on after `sent_count`
    messages."""
    return f"Stopped on an API error after {sent_count} message(s) to carry on: {stop.words}"
