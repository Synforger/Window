"""The tables of accounts the machines give each other (`GET /agent-messages/deck/accounts`): what this machine answers
(the accounts of its default and of each tier by the mark of the tier, what makes 1% of each account's window, when each
window resets; no path, label or title), and the receipt of the others' every few minutes, after which what was stamped
provisionally is settled in the books kept here, as far as the tables at hand allow. Reads the configuration, the yardstick and the usage records.
Used by `routes/deck_peer.py` and `deck/loops.py`.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from backend._common import config as _config
from backend.accounts.tier_account_settings import TierAccounts
from backend.deck.doors import deck_wake
from backend.deck.doors.open_books import database_of
from backend.deck.doors.yardstick import Yardstick
from backend.deck.rules.dates import format_time
from backend.deck.rules.peer_table import Pair, PeerTable
from backend.deck.service import spent_service
from backend.deck.store import peer_account_tables
from backend.deck.store.book_declarations import read_declarations
from backend.peers.peer_call import call_peer
from backend.usage.usage import latest_from_tail, read_all_rate_limits_tail

logger = logging.getLogger(__name__)

PEER_ACCOUNTS_PATH = "/agent-messages/deck/accounts"
#: A machine that sleeps must not hold the look up
ACCOUNTS_TIMEOUT_SEC = 20.0


def given() -> PeerTable:
    """This machine's table, as another machine is to apply it: every side filled with the default account where the table
    leaves it open."""
    yardstick = Yardstick.read()
    table, default = yardstick.accounts.table, yardstick.accounts.default_account

    def filled(entry: TierAccounts) -> Pair:
        resolved = entry.resolved()
        return resolved.parent or default, resolved.child or default

    accounts = sorted({*_config.ACCOUNTS, *yardstick.accounts.names()})
    # this machine's own measures alone: one taken from another machine is not told back as this one's
    weights = {account: weight for account in accounts if (weight := yardstick.own_weight_of(account)) is not None}
    tail = read_all_rate_limits_tail()
    resets = {account: reset for account in accounts
              if isinstance(reset := latest_from_tail(tail, account_id=account).get("seven_day_resets_at"), (int, float)) and reset > 0}
    rows = {mark: filled(entry) for mark, entry in table.rows.items()}
    return PeerTable(_now(), filled(table.default), rows, weights, resets)


async def receive() -> int:
    """Ask every other machine for its table and keep what it gives, then settle what is provisional (a row of this machine's
    own tabs needs no other table, so this runs though nothing was received). A machine that does not answer, or whose
    version has no such door, leaves the last one kept. → how many tables were received."""
    received = 0
    for machine, peer in _config.AGENT_MESSAGE_PEERS.items():
        reply = await call_peer(machine, peer, PEER_ACCOUNTS_PATH, timeout=ACCOUNTS_TIMEOUT_SEC)
        table = PeerTable.from_json(reply.body, _now()) if reply.status == 200 else None
        if table is None:
            logger.info("deck accounts: none received from %s (status %s)", machine, reply.status)
            continue
        await asyncio.to_thread(peer_account_tables.keep, machine, table)
        received += 1
    await asyncio.to_thread(_settle_books)
    return received


def _settle_books() -> None:
    yardstick = Yardstick.read()
    for declaration in read_declarations().books:
        if not declaration.database_file.is_file():
            continue
        taken = spent_service.settle_provisional(database_of(declaration), yardstick)
        if taken:
            logger.info("deck accounts: %d rows of the book %s took the table of another machine", taken, declaration.name)
            deck_wake.changed(declaration.name)


def _now() -> str:
    return format_time(datetime.now(timezone.utc))
