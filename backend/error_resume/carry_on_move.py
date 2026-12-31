"""Moves a tab to the account it is to be reopened on before a patrol types its message to carry on, and says whether
the message is still to be typed once it has moved. The patrols type while they hold the tab's claim, and the move claims
the tab itself, so it is made first, outside their claim.

The move is made as one to carry on (`account_move.move_tab_account`): the save that writes the account also owes the tab
a message to carry on (`owes_carry_on`), so that a backend stopped after it, or a message that is not typed, leaves it to
the account hold (`account_hold/`). A patrol takes that debt off in the save that marks its own message, and puts it back
when nothing was typed.

The stop a patrol found before the move is the one it answers: a record written for another account's folder may not hold
the row of the stop, so it is not read again.

Used by `error_patrol.py`, `login_patrol.py` and `limit_resume/resume_patrol.py`.
"""
from __future__ import annotations

import asyncio
from enum import Enum

from backend._common.state import SessionDef, save_sessions_meta
from backend.child_watch.child_memo import DONE, memo_state
from backend.child_watch.child_work import memo_of


class CarryOnMove(Enum):
    """What became of the move a tab may need before it is typed to."""
    NOT_NEEDED = "not_needed"   # the tab is where it is to be typed to: it is read and judged again as usual
    MOVED = "moved"             # it was moved: the stop found before is answered (`is_left_to_type`)
    NOT_MADE = "not_made"       # it was to be moved and is not ready (not moved, or moved and not opened): type nothing


async def move_to_carry_on(meta: SessionDef) -> CarryOnMove:
    """Move a sleeping tab, or a tab with no claude, when it is to be reopened on another account; any other tab is left.
    Call it without the tab's claim."""
    # Imported here: the account hold imports the account fallback, which sends its messages through the message route.
    from backend.account_hold.new_conversation_account import move_before_reopen  # noqa: PLC0415
    before = meta.account_id
    if not await move_before_reopen(meta.id, carries_on=True):
        return CarryOnMove.NOT_MADE
    return CarryOnMove.MOVED if meta.account_id != before else CarryOnMove.NOT_NEEDED


async def is_left_to_type(meta: SessionDef) -> bool:
    """Whether a tab just moved to be carried on is still to be typed to, read inside the claim. A tab stopped at a line
    meanwhile, one still to be told it was cut off and one whose debt another message paid are left to whoever did it. A
    child that reported its work done has nothing to carry on: its debt is taken off."""
    if meta.held_at is not None or meta.lost is not None or not meta.owes_carry_on:
        return False
    if meta.child and await asyncio.to_thread(lambda: memo_state(memo_of(meta))) == DONE:
        meta.owes_carry_on = False
        save_sessions_meta()
        return False
    return True
