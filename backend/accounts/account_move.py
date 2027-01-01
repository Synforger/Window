"""Moves a tab to another account in place: the same tab, with the same name, continues its conversation under the
other account. The conversation up to its latest clean point is written into that account's projects folder, the
tab's claude is stopped, and the tab starts again resuming it there. It is always a new session, also when the two
accounts keep their records in one folder (it is then written next to its source): Claude Code writes the login that
started a session into its record (`session-owner`), and stops at a window that asks what to do when another login
opens it. A session the client writes names no login, and takes that of the account that opens it.

A tab that names a conversation whose record is gone has nothing to carry over: its terminal is ended and only its
account is written (`write_account_of_empty_tab`).

A move that stops the claude of a tab set up for asks cuts the turn an ask waits for, and nothing carries it on: the
wait is ended at once, so that the program can ask again, and the tab's working mark goes down (`_stop_for_move`).

Used by `routes/sessions.py` (= the operator moving a tab by hand, which pins the tab to the account it chose), by the
switch of whole agents (`switch_mover.py`) and by the account fallback (`account_fallback/fallback_patrol.py`), which also records where the tab belongs and removes the
record the client wrote into the account the tab leaves (never one of a folder the accounts share: it is the tab's
conversation).
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import replace
from pathlib import Path

from fastapi import HTTPException

import backend._common.config as config
from backend._common.busy_mark import lower_busy_at_cut
from backend._common.config import default_account_id
from backend._common.errors import raise_error
from backend._common.state import SessionDef, save_sessions_meta, sessions_meta, sessions_overview
from backend.accounts.queued_words import read_unread_words
from backend.accounts.tab_restart import reset_tab_status, stop_tab_claude
from backend.ask import turn_waiters
from backend.fork.lineage import LineageCut, source_record, write_lineage
from backend.jsonl import resolver as jsonl_resolver
from backend.sleep.sleep_sensors import note_woken
from backend.terminal.pty_discover import look_for_claude
from backend.terminal.session_resolver import last_resumable_claude_sid, takes_asks
from backend.terminal.stop_result import StopResult

logger = logging.getLogger(__name__)

# The field of a `tab_not_stopped` error that says the pane could not be read, so that nothing was touched.
_PANE_UNREAD = "pane_unread"


def is_pane_unread(error: HTTPException) -> bool:
    """Whether a move was refused because the tab's pane could not be read: it may go through moments later."""
    detail = error.detail
    return isinstance(detail, dict) and detail.get("params", {}).get(_PANE_UNREAD) is True


def holds_no_conversation(session_id: str, meta: SessionDef) -> bool:
    """Whether the tab has no conversation to carry over or reopen: no record of its claude to be read, no conversation
    it was put to sleep in or forked from, and none the bindings name for a reopening (`last_resumable_claude_sid`). A
    tab asked for a new conversation holds none either, whatever is still named, unless a claude runs in it.
    Blocking (files)."""
    if jsonl_resolver.resolve_jsonl(session_id, prefer="live") is not None:
        return False
    if meta.new_conversation is not None:
        return True
    return (not meta.resume_session_id and meta.sleeping_claude_sid() is None
            and last_resumable_claude_sid(session_id) is None)


def write_account_only(meta: SessionDef, account_id: str, *, fallback_from: str | None, pin: bool = False) -> None:
    """Write the account the tab runs on and the one it belongs to, and nothing else: no record is carried over, no claude
    stopped and no terminal opened. For a tab that holds no conversation to carry (`holds_no_conversation`), and for a
    tab no conversation of which can be reopened (`new_conversation_account`: it has a record, which is then left
    where it is)."""
    meta.account_id = account_id
    meta.fallback_from = fallback_from
    meta.moves_at_break = False
    meta.moves_now = False
    meta.account_pinned = meta.account_pinned or pin
    save_sessions_meta()
    sessions_overview.notify()


def has_record_to_open(session_id: str) -> bool:
    """Whether a record of a conversation of the tab is on disk (`source_record`). A name whose file is gone is no
    record. Blocking (files)."""
    record = source_record(session_id)
    return record is not None and record.is_file()


async def write_account_of_empty_tab(session_id: str, account_id: str, *, fallback_from: str | None,
                                     pin: bool = False) -> None:
    """Put a tab with nothing to carry over on `account_id`: end its terminal, which was made for the account it had,
    and write the account. The next message starts a new conversation there. Raises `tab_not_stopped` when the terminal
    could not be ended; nothing is written then."""
    stopped = await _stop_for_move(session_id)
    if not stopped:
        raise_error(409, "tab_not_stopped", "このタブの Claude を止められなかったので、 口座は移していません",
                    **({_PANE_UNREAD: True} if stopped is StopResult.PANE_UNKNOWN else {}))
    meta = sessions_meta[session_id]
    meta.resume_session_id = None
    write_account_only(meta, account_id, fallback_from=fallback_from, pin=pin)
    await reset_tab_status(session_id)


async def move_tab_account(session_id: str, account_id: str, *, cut: LineageCut = LineageCut.CLEAN_TURN,
                           fallback_from: str | None = None, pin: bool = False,
                           carries_on: bool = False, keeps_queued: bool = False) -> SessionDef:
    """Move the tab to `account_id` (= an account of the configuration) and return its definition. A tab already on
    that account is left alone. A tab with no conversation yet (= a tier tab before its first message) only changes
    its account. `cut` says where the conversation is carried to. `fallback_from` is the account the tab belongs to
    when this move is the account fallback's (= it then runs elsewhere on purpose); any other move leaves the tab
    belonging to the account it moves to. `pin` is the operator's own move: the tab is pinned to the account it was moved
    to, in the same step that writes the account, and a tab that is on that account already belongs to it from now on
    (`fallback_from` is cleared) and is pinned too: the pin brings a pinned tab back to the account it belongs to, so
    a stale `fallback_from` would send it back off the account that was chosen. Raises the HTTP error of
    `write_lineage` when there is no point to carry the conversation from (then the tab is not pinned), and
    `tab_not_stopped` when its claude could not be stopped (nothing of the tab is then changed, but the mark
    `launch_owed` unless the pane could not be read, which `is_pane_unread` tells of the error), and
    `spawn_failed` when the tab cannot be opened under the new account (it is pinned: it runs there). `carries_on` is a
    move made to send the tab a message to carry on: the save that writes the account also owes the tab that message
    (`owes_carry_on`) and takes the mark of a stop at a line off (`held_at`), so that a backend stopped after it, or a
    message that is not typed, leaves the message to the account hold. `keeps_queued` is a move that may stop a claude in
    the middle of an answer: the texts still in its queue (`queued_words.py`) are kept for the tab, ahead of the other
    kept messages, and handed over after the message to carry on, which the tab is then owed."""
    meta = sessions_meta[session_id]
    if account_id == (meta.account_id or default_account_id()):
        if pin:
            meta.fallback_from = None
            meta.moves_at_break = False
            meta.account_pinned = True
            save_sessions_meta()
            sessions_overview.notify()
        return meta
    if holds_no_conversation(session_id, meta):
        # A tab with no conversation yet (= a tier tab before its first message) only changes its account: there is
        # nothing to carry over, and its first message starts it under the new account.
        write_account_only(meta, account_id, fallback_from=fallback_from, pin=pin)
        return meta
    if not await asyncio.to_thread(has_record_to_open, session_id):
        await write_account_of_empty_tab(session_id, account_id, fallback_from=fallback_from, pin=pin)
        return meta
    record = await asyncio.to_thread(source_record, session_id) if keeps_queued else None
    written = await asyncio.to_thread(write_lineage, session_id, None, account_id, cut=cut)
    owed_before = meta.owes_carry_on
    # Looked at and saved before the claude is stopped, so that a backend stopped from here on has the texts, and looked
    # at again once it has ended, for what came in between.
    from backend.account_hold import kept_queue  # noqa: PLC0415 (= the account hold imports this package)
    earlier = kept_queue.carried_count(meta)       # of a move before this one, not yet typed: these go after them
    queued = await _keep_queued(meta, record, written.path, earlier, 0) if record is not None else 0
    stopped = await _stop_for_move(session_id)
    if not stopped:
        if queued and (stopped is StopResult.PANE_UNKNOWN or await _claude_runs(session_id)):
            kept_queue.remove_carried(meta, earlier, queued)    # the claude has them in its queue still
            meta.owes_carry_on = owed_before
            save_sessions_meta()
        # the new record is the client's own and no claude opened it: it goes by its own path, whichever folder it is in
        written.path.unlink(missing_ok=True)
        unread = stopped is StopResult.PANE_UNKNOWN
        if not unread:                  # nothing was touched for an unread pane, so no claude is owed there
            # The claude may have ended all the same (its terminal was not seen to be gone), and nothing else would
            # open such a tab: the hold's patrol does, and takes the mark off a tab whose claude still runs.
            meta.launch_owed = True
            save_sessions_meta()
        raise_error(409, "tab_not_stopped", "このタブの Claude を止められなかったので、 口座は移していません",
                    **({_PANE_UNREAD: True} if unread else {}))
    if record is not None:
        await _keep_queued(meta, record, written.path, earlier, queued)
    previous_copy = meta.fallback_copy
    meta.account_id = account_id
    meta.resume_session_id = written.claude_id
    if meta.lost is not None:
        # the move carries the conversation over: a stop still to be told (`lost_resume/`) is now of the one it opens
        meta.lost = replace(meta.lost, claude_sid=written.claude_id)
    meta.fallback_from = fallback_from
    meta.moves_at_break = False
    meta.moves_now = False
    meta.fallback_copy = str(written.path) if fallback_from is not None and written.moved else None
    meta.account_pinned = meta.account_pinned or pin
    if carries_on:
        meta.owes_carry_on = True
        meta.held_at = None
    if meta.sleep is not None:
        # The move starts a claude, so the tab sleeps no more. A mark left would be read before `resume_session_id`
        # when the accounts share their records, and would keep a tab whose claude did not come up from being opened
        # again (`launch_owed` is picked up only for a tab that does not sleep).
        meta.sleep = None
        note_woken(session_id)
    meta.launch_owed = True            # until the claude of the terminal opened below announces itself
    save_sessions_meta()
    from backend.jsonl.routes import request_sid_tail_reset  # noqa: PLC0415
    request_sid_tail_reset(session_id)
    from backend.terminal.routes import ensure_pty_session_for  # noqa: PLC0415
    try:
        await ensure_pty_session_for(session_id)
    except Exception:
        logger.exception("account move spawn phase failed for %s", session_id)
        raise_error(500, "spawn_failed", "移した先で会話を開けませんでした")
    await reset_tab_status(session_id)
    sessions_overview.notify()
    if previous_copy is not None:
        remove_written_copy(previous_copy)
    return meta


async def _stop_for_move(session_id: str) -> StopResult:
    """Stop the claude of the tab for a move. In a tab set up for asks a claude that was there is stopped in the middle of
    whatever an ask waits for: once it has ended, the wait ends too and the tab counts as not working."""
    meta = sessions_meta.get(session_id)
    # A tab that sleeps has no claude to cut off: a move of it may be the wake an ask itself waits for.
    cuts = meta is not None and meta.sleep is None and takes_asks(session_id) and await _claude_runs(session_id)
    stopped = await stop_tab_claude(session_id)
    if stopped and cuts:
        lower_busy_at_cut(session_id)
        turn_waiters.end_for_account_move(session_id)
    return stopped


async def _keep_queued(meta: SessionDef, record: Path, written: Path, at: int, kept: int) -> int:
    """Keep the texts still in the queue of the tab's claude among its kept messages, from the place `at`, and owe the tab
    the message to carry on, which goes before them. `kept` of them are there from an earlier look. → how many are there
    now."""
    # Imported here: the account hold imports this package.
    from backend.account_hold import kept_queue  # noqa: PLC0415
    from backend.account_hold.hold_envelope import is_continue_envelope  # noqa: PLC0415
    words = await asyncio.to_thread(read_unread_words, record, written, skip=is_continue_envelope)
    if len(words) <= kept:
        return kept
    kept_queue.insert_carried(meta, words[kept:], at + kept, time.time())
    meta.owes_carry_on = True
    save_sessions_meta()
    logger.info("account move: kept the texts still in the queue of the claude session=%s count=%d", meta.id,
                len(words))
    return len(words)


async def _claude_runs(session_id: str) -> bool:
    """Whether a claude may still run in the tab: one is seen, or the pane cannot be read."""
    look = await asyncio.to_thread(look_for_claude, session_id)
    return not look.is_known or look.pid is not None


def _is_projects_folder(folder: Path) -> bool:
    """Whether `folder` is the projects folder of a configured account (the same folder, however it is spelled)."""
    key = config.entity_key(folder)
    return key is not None and any(config.entity_key(known) == key for known in config.CLAUDE_PROJECTS_DIRS)


def remove_written_copy(path: str) -> bool:
    """Delete a record the client wrote into an account's projects folder for a fallback move, once the tab has left
    that account. Only a `.jsonl` file directly inside a project folder of a configured account is deleted: what
    the tab's data holds is never trusted to name any other file. A folder that two accounts share holds the tab's
    own conversation, so nothing in it is deleted. True when a file was deleted."""
    target = Path(path)
    folder = target.parent.parent
    if target.suffix != ".jsonl" or not _is_projects_folder(folder):
        logger.warning("account move: not deleting %s, it is not a record in an account's projects folder", path)
        return False
    if len(config.accounts_sharing(folder)) > 1:
        logger.info("account move: not deleting %s, the accounts share this folder", path)
        return False
    try:
        target.unlink()
    except FileNotFoundError:
        return False
    except OSError:
        logger.warning("account move: could not delete the record the client wrote: %s", path, exc_info=True)
        return False
    logger.info("account move: deleted the record the client wrote path=%s", path)
    return True
