"""The messages the client sends a parent tab about a child: that it stopped without reporting (`child-stopped`: the child, its
title and why it stopped) and that it has used up a step of its consumption line (`child-usage`: the child, its title and
how much it has used). The first line is the one the client's own notices begin with, so a reader can tell the operator did
not type it.

Used by `watch_patrol.py`.
"""
from __future__ import annotations

from backend.child_watch.watch_judgement import API_ERROR, LIMIT, LOST, NOT_STARTED, PERMISSION
from backend.jsonl.jsonl_predicates import CLIENT_NOTICE_OPENING as OPENING
from backend.jsonl.jsonl_predicates import client_envelope, plain_attr

TAG = "child-stopped"

_BODY = {
    LIMIT: ("A usage limit stopped this child before it reported. Once the limit is over it is told to carry on "
            "(by Claude Code itself, or by the client when the child's claude was started again since), so it needs "
            "nothing from you unless it stays stopped."),
    API_ERROR: ("An API error ended this child's turn, and the client's messages to carry on did not get it going again "
                "(see the end of its conversation). Send it a message to carry on once the API answers again, or "
                "close it."),
    LOST: ("This child's claude went away in the middle of its work and the client could not start it again. Look at "
           "the end of its conversation, then send it a message or close it."),
    NOT_STARTED: ("The client could not start this child's new conversation with the words its last one handed over. "
                  "The words are kept: the next message you send it starts that conversation with them. Or close it."),
    PERMISSION: ("This child has waited for five minutes at a permission window that nobody answered. Its turn is open, so "
                 "it is not stopped and will not report: the window is on its screen in the client (answer it there), "
                 "or read the end of its conversation for the call it asks about."),
}
_IDLE_BODY = ("This child is waiting for input and has not reported. It stopped without running `tabs report`: "
              "read the end of its conversation, then send it a message or close it.")


def child_stopped_envelope(child_id: str, title: str, reason: str) -> str:
    """The message that tells a parent tab its child `child_id` (named `title`) stopped for `reason` (`LIMIT` or
    `IDLE`, `API_ERROR`, `LOST`, `NOT_STARTED` or `PERMISSION` of `watch_judgement.py`)."""
    return client_envelope(OPENING, TAG, _BODY.get(reason, _IDLE_BODY), {"child": child_id, "title": title, "reason": reason})


USAGE_TAG = "child-usage"


def child_usage_envelope(child_id: str, title: str, used_pct: float, line_pct: float, step: int,
                         substituted: dict[str, str] | None = None) -> str:
    """The message that tells a parent tab its child `child_id` (named `title`) has used `used_pct`% of one 7-day window of
    its account, past `step` of the line `line_pct` (`usage_judgement.step_to_tell`: the line times 2^(step-1)).
    `substituted` names the models of the count that have no price of their own, and whose price they were counted at."""
    next_pct = line_pct * 2 ** step
    stood_in = ", ".join(f"{model} at the price of {other}" for model, other in sorted((substituted or {}).items()))
    note = f"The table has no price for some models of this count, which counts {plain_attr(stood_in)}.\n" if stood_in else ""
    words = (f"This child has used as much as {used_pct:.2f}% of one 7-day window of its account, past the line of "
             f"{line_pct * 2 ** (step - 1):g}% (step {step}; the next notice is at {next_pct:g}%). Read the end of its "
             f"conversation, then let it go on, narrow its work, or stop it.\n{note}").rstrip("\n")
    return client_envelope(OPENING, USAGE_TAG, words, {"child": child_id, "title": title, "used_pct": f"{used_pct:.2f}",
                                                       "line_pct": f"{line_pct:g}", "step": step})
