"""Telling the tabs the notes, once: the changes the repo declares (`backend/deck/changes/deck_changes.json`, read by `rules/change_notes.py`), the notices a tab put out
(`change_notice_post.py`, kept in the state) and those the other machine told. A note says when it is told. One told `now` goes to the tabs of this machine that work in a tier and whose
claude is running (a message that does not wake a sleeping tab); one told at the `next_start` is sent to no tab. Either is handed to the other machine through its door (`PEER_PATH`),
which tells its own tabs the same way. A tab that was not sent a note reads it in `tabs deck mine` (`unread_for`), once. A note reaches only the tiers it names and those below them,
up to its last day, and no tab opened after it was put out (`ChangeNote.reaches`). A tab started in no tier (one a program opens
and talks to, which would answer the note in place of the program) is sent nothing; if it does use Deck, `mine` says the notes to it as to any tab. What was told, to which tab and
to which machine, is kept in a file of the backend's state, so that a note is not said twice, also after a restart. The file is written at each tab, and a tab a note is on its way to is
held in `_claimed`: both machines take a deploy at the same time, so the other machine's note arrives while this one is still telling its own tabs or waits for that machine's answer. Called by `loops.py` (once after the start of the backend),
`change_notice_post.py`, `routes/deck.py` (`mine`, the list of the notes) and `routes/deck_peer.py` (the other machine's note).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
from datetime import date
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import quote

from backend._common import config as _config
from backend._common import paths
from backend._common.errors import raise_error
from backend._common.state import sessions_meta
from backend.deck.doors.caller import tier_id_of_tab
from backend.deck.doors.tier_id import tiers_above
from backend.deck.rules.change_notes import WHEN_NOW, ChangeNote, change_text, note_of, parse_changes
from backend.jsonl.jsonl_predicates import CLIENT_NOTICE_OPENING
from backend.peers.peer_call import call_peer

logger = logging.getLogger(__name__)

REPO_DECLARATION_PATH = Path(__file__).resolve().parents[1] / "changes" / "deck_changes.json"
# Where the declaration is read from (a test points it elsewhere).
DECLARATION_PATH = REPO_DECLARATION_PATH
# The door the other machine tells its tabs by (accepted only from a configured machine's address). The same path with the id of a note answers that machine's ask-back.
PEER_PATH = "/agent-messages/deck/change-notices"
PEER_TIMEOUT_SEC = 20.0
STATE_NAME = "deck_change_notices.json"

Delivery = Callable[[str, str], Awaitable[object]]
Running = Callable[[str], bool]

# Held around each read and write of the state file, and of `_claimed` (the loop and the threads of `tabs deck mine` both use them).
_lock = threading.Lock()
# The notes on their way to a tab now, as (note id, tab id).
_claimed: set[tuple[str, str]] = set()


def state_path() -> Path:
    return paths.DATA_DIR / STATE_NAME


def _read_state() -> dict:
    try:
        body = json.loads(state_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"notes": {}, "sent": {}}
    except (OSError, ValueError):
        logger.warning("deck change notices: the state file cannot be read; what was told is taken as nothing", exc_info=True)
        return {"notes": {}, "sent": {}}
    return {"notes": body.get("notes") or {}, "sent": body.get("sent") or {}}


def _write_state(state: dict) -> None:
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(temporary, path)


def declared() -> list[ChangeNote]:
    """The changes the repo declares (none when the file is not there or is not a declaration: the reason is logged)."""
    try:
        return parse_changes(DECLARATION_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError):
        logger.warning("deck change notices: the declaration cannot be read (%s)", DECLARATION_PATH, exc_info=True)
        return []


def _known(state: dict) -> list[ChangeNote]:
    """The declared notes, then the ones the other machine told that this repo does not declare."""
    notes = declared()
    have = {note.id for note in notes}
    return [*notes, *(note_of(found) for note_id, found in state["notes"].items() if note_id not in have)]


def tier_tabs() -> list[str]:
    """The tabs a change is sent to: each tab that works in a tier and is not a child (a child is opened for one piece of work and reads its parent's message)."""
    return [tab_id for tab_id, meta in sessions_meta.items() if not meta.child and meta.parent_id is None and meta.working_tier() is not None]


def _sent(state: dict, note_id: str, key: str) -> list[str]:
    return state["sent"].get(note_id, {}).get(key, [])


def _has(state: dict, note_id: str, tab_id: str) -> bool:
    """Whether the tab has the note: it was told it, or it is the tab that put it out."""
    return tab_id in _sent(state, note_id, "tabs") or state["sent"].get(note_id, {}).get("by") == tab_id


def _reaches(note: ChangeNote, tab_id: str, today: date) -> bool:
    """Whether the note is still for the tab `tab_id` of this machine (no tab that was closed)."""
    meta = sessions_meta.get(tab_id)
    if meta is None:
        return False
    tier_id = tier_id_of_tab(tab_id)
    return note.reaches((tier_id, *tiers_above(tier_id)), meta.created_at, today)


def _mark(note_id: str, key: str, value: str) -> None:
    """Keep in the file that `note_id` was told to `value` (`key`: "tabs" or "peers")."""
    with _lock:
        state = _read_state()
        sent = state["sent"].setdefault(note_id, {"tabs": [], "peers": []})
        if value not in sent[key]:
            sent[key].append(value)
            _write_state(state)


def keep(note: ChangeNote, *, by: str | None = None) -> None:
    """Keep a note this machine's repo does not declare, for the tabs that read it when they start. `by` is the tab that put it out, which is not told its own note."""
    with _lock:
        state = _read_state()
        if note.id not in state["notes"]:
            state["notes"][note.id] = note.as_json()
            if by is not None:
                state["sent"].setdefault(note.id, {"tabs": [], "peers": []})["by"] = by
            _write_state(state)


def _claim(note_id: str, tab_id: str) -> bool:
    """Take the telling of `note_id` to `tab_id`. False when the tab was told, or another sender is telling it now."""
    with _lock:
        if (note_id, tab_id) in _claimed or _has(_read_state(), note_id, tab_id):
            return False
        _claimed.add((note_id, tab_id))
        return True


def _release(note_id: str, tab_id: str) -> None:
    with _lock:
        _claimed.discard((note_id, tab_id))


async def tell_running_tabs(note: ChangeNote, running: Running, deliver: Delivery) -> int:
    """Tell `note` to each tab of this machine it reaches that has not got it and whose claude is running. → how many were told. Nothing is sent of a note told at the next start."""
    if note.when != WHEN_NOW:
        return 0
    today = date.today()
    told = 0
    for tab_id in tier_tabs():
        if not _reaches(note, tab_id, today) or not await asyncio.to_thread(running, tab_id) or not await asyncio.to_thread(_claim, note.id, tab_id):
            continue
        try:
            await deliver(tab_id, change_text(note, CLIENT_NOTICE_OPENING))
            await asyncio.to_thread(_mark, note.id, "tabs", tab_id)
            told += 1
        except Exception:  # noqa: BLE001 (a tab that could not be told is told when it starts, or at the next start of the backend)
            logger.warning("deck change notice %s not delivered to %s", note.id, tab_id, exc_info=True)
        finally:
            _release(note.id, tab_id)
    return told


def _doors(running: Running | None, deliver: Delivery | None) -> tuple[Running, Delivery]:
    """The client's own way to see whether a tab's claude runs and to send it a message, where none is given."""
    if running is None or deliver is None:
        from backend.routes.agent_messages import _tab_running, deliver_or_keep  # noqa: PLC0415 (loaded when first needed)
        running, deliver = running or _tab_running, deliver or deliver_or_keep
    return running, deliver


async def spread(note: ChangeNote, *, running: Running | None = None, deliver: Delivery | None = None, peers: dict | None = None,
                 call: Callable[..., Awaitable] | None = None) -> int:
    """Tell `note` to this machine's running tabs, and hand it to the door of each other machine that has not taken it. → how many tabs were told."""
    running, deliver = _doors(running, deliver)
    told = await tell_running_tabs(note, running, deliver)
    for name, peer in (_config.AGENT_MESSAGE_PEERS if peers is None else peers).items():
        if name in _sent(await asyncio.to_thread(_read_state), note.id, "peers"):
            continue
        reply = await (call or call_peer)(name, peer, PEER_PATH, note.as_json(), timeout=PEER_TIMEOUT_SEC)
        if reply.answered and reply.status == 200:
            await asyncio.to_thread(_mark, note.id, "peers", name)
        else:
            logger.info("deck change notice %s not taken by %s yet (status=%s)", note.id, name, reply.status)
    return told


async def announce(*, running: Running | None = None, deliver: Delivery | None = None, peers: dict | None = None,
                   call: Callable[..., Awaitable] = call_peer) -> int:
    """Spread the notes that are not past their last day and that this machine has not spread yet (`spread`). → how many messages were delivered."""
    today = date.today()
    told = 0
    for note in _known(await asyncio.to_thread(_read_state)):
        if not note.is_expired(today):
            told += await spread(note, running=running, deliver=deliver, peers=peers, call=call)
    return told


def answer_for(note_id: str) -> dict[str, Any] | None:
    """The note `note_id` as this machine knows it, for the machine it was told to to ask back (None: this machine knows no such note)."""
    return next((note.as_json() for note in _known(_read_state()) if note.id == note_id), None)


async def _asked_back(machine: str, peer: dict, note: ChangeNote, call: Callable[..., Awaitable]) -> bool:
    """Whether the machine says it knows exactly this note: the address of a call does not tell its backend from another program there."""
    reply = await call(machine, peer, f"{PEER_PATH}/{quote(note.id, safe='')}", timeout=PEER_TIMEOUT_SEC)
    if not reply.answered or reply.status != 200:
        return False
    try:
        return note_of(reply.body) == note
    except ValueError:
        return False


async def take(machine: str, peer: dict, found: dict, *, call: Callable[..., Awaitable] | None = None) -> int:
    """`receive` for a note that came through the door from `machine`, once that machine says it told it (403 `deck_change_notice_unverified` otherwise: it hands the
    note over again at its next start). `ValueError` for what is no note. → how many tabs were told."""
    if not await _asked_back(machine, peer, note_of(found), call or call_peer):
        raise_error(403, "deck_change_notice_unverified", f"{machine} の機械が、 この知らせを出したと認めませんでした", machine=machine)
    return await receive(found, sender=machine)


async def receive(found: dict, *, sender: str | None = None, running: Running | None = None, deliver: Delivery | None = None) -> int:
    """The other machine tells a note: keep it (the notes of this machine's declaration are not touched) and, when it is told now, tell this machine's running tabs. → how many were told.
    `sender`, the name of that machine, is written down as having the note, so that it is not told back."""
    note = note_of(found)
    running, deliver = _doors(running, deliver)
    await asyncio.to_thread(keep, note)
    if sender is not None:
        await asyncio.to_thread(_mark, note.id, "peers", sender)
    return await tell_running_tabs(note, running, deliver)


def unread_for(tab_id: str) -> list[ChangeNote]:
    """The notes for this tab that it has not been told, and mark them told to it: `tabs deck mine` says them once, when the tab starts (one that is on its way to the tab now is left to
    that message). Nothing for a child tab or a tab this machine does not know."""
    meta = sessions_meta.get(tab_id)
    if meta is None or meta.child or meta.parent_id is not None:
        return []
    today = date.today()
    with _lock:
        state = _read_state()
        unread = [note for note in _known(state)
                  if (note.id, tab_id) not in _claimed and not _has(state, note.id, tab_id) and _reaches(note, tab_id, today)]
        for note in unread:
            state["sent"].setdefault(note.id, {"tabs": [], "peers": []})["tabs"].append(tab_id)
        if unread:
            _write_state(state)
    return unread


def listed() -> list[dict[str, Any]]:
    """The notes that are not past their last day, each with how many tabs of this machine got it (`told_tabs`), the other machines that took it (`told_peers`)
    and those that have not yet (`waiting_peers`)."""
    names = list(_config.AGENT_MESSAGE_PEERS)
    today = date.today()
    with _lock:
        state = _read_state()
    return [{**note.as_json(), "told_tabs": len(_sent(state, note.id, "tabs")), "told_peers": _sent(state, note.id, "peers"),
             "waiting_peers": [name for name in names if name not in _sent(state, note.id, "peers")]}
            for note in _known(state) if not note.is_expired(today)]
