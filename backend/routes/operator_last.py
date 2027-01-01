"""The operator's words in a conversation, for the next conversation of the same tab (= `<operator-last>` in the
envelope that starts it after a rollover). The closing session writes its own handover, which can miscopy what the
operator asked; the words themselves, taken from the record by the machine, let the next session check the handover
against them. Agents do not copy them.

What is carried: every prompt the operator typed in the closed conversation that its close did not settle, each with its
time and never cut. The close marks each prompt it took in the tier's `log.md` (or its journal), which
`rollover/close_marks.py` reads: the settled ones are not carried again. The open ones, the ones with no mark that can be
read, what arrived after the close and every prompt of a conversation cut before its close are. Where marks were expected
and could not be read, one line of the element says so. Over the caps (`operator_last.max_count` / `max_bytes` in the
config), the newest go in first and one line says how many were left out.

The same reading as `--operator-said` (`agent_messages.last_operator_text`) and the rollover's watch, which all read the
operator's words with `jsonl_predicates.operator_words_in`: what a person typed at the terminal, including what was
typed while Claude was at work, the words after the client's envelopes at a prompt's head and the answers to tickets;
the other tabs' messages, the client's notices, the background notices and the commands run with `!` are not the
operator's. What the operator typed into the turn that closes and Claude has not read yet is in the record only as a row
of its queue, which ends with the claude: those words are carried too (`accounts/queued_words.py`). Used by
`routes/rollover.py`.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Callable

from backend.jsonl.jsonl_predicates import operator_words_in
from backend.rollover.close_marks import close_marks, keeps_closes
from backend.routes.agent_messages import entered_text, lines_from_the_end

logger = logging.getLogger(__name__)

#: The caps a config without `operator_last` gets
MAX_COUNT = 30
MAX_BYTES = 12 * 1024
#: The element that holds them in the start envelope
TAG = "operator-last"


def operator_words(record: Path | None) -> list[tuple[str, str]]:
    """`(time, words)` of every prompt the operator typed in `record`, oldest first. → [] when it cannot be read."""
    found: list[tuple[str, str]] = []
    if record is None:
        return found
    try:
        for raw in lines_from_the_end(record):
            if b'"user"' not in raw and b"queued_command" not in raw:
                continue
            try:
                row = json.loads(raw)
            except ValueError:
                continue
            text = entered_text(row) if isinstance(row, dict) else None
            words = operator_words_in(text) if text else ""
            if words:
                found.append((str(row.get("timestamp") or ""), words))
    except OSError:
        logger.warning("rollover: the record to take the operator's words from could not be read: %s", record)
    return found[::-1]


def queued_words(record: Path) -> list[tuple[str, str]]:
    """`(time, words)` of the operator's texts still in the queue of the claude that writes `record`, oldest first."""
    from backend.accounts.queued_words import read_waiting_words  # noqa: PLC0415  (= only a rollover reads the queue)
    try:
        waiting = read_waiting_words(record, skip=lambda text: not operator_words_in(text))
    except OSError:
        logger.warning("rollover: the queue could not be read from the record: %s", record)
        return []
    return [(at, operator_words_in(text)) for at, text in waiting]


def carried(words: list[tuple[str, str]], settled: set[str], max_count: int = MAX_COUNT,
            max_bytes: int = MAX_BYTES) -> tuple[list[tuple[str, str]], int]:
    """The prompts to carry (= not settled), newest first, and how many of them the caps left out."""
    wanted = [item for item in words if item[0] not in settled]
    taken: list[tuple[str, str]] = []
    size = 0
    for item in reversed(wanted):
        weight = len(item[1].encode("utf-8"))
        if len(taken) >= max_count or (taken and size + weight > max_bytes):
            break
        taken.append(item)
        size += weight
    return taken, len(wanted) - len(taken)


def _local(time: str) -> str:
    try:
        return datetime.fromisoformat(time.replace("Z", "+00:00")).astimezone().isoformat(timespec="seconds")
    except ValueError:
        return time


def marks_note(marks: dict[str, bool | None]) -> str | None:
    """The line that says the marks of the close could not be read (= so that a prompt carried for that reason is not
    taken for one the close left open). → None when every numbered prompt has a mark."""
    if not marks:
        return ("(no mark of a close was found for these prompts: all are carried, and some may already be settled. "
                "Check the handover before acting on them)")
    unread = sum(settled is None for settled in marks.values())
    if not unread:
        return None
    return (f"(the close's mark could not be read for {unread} of the prompts it numbered: these may already be settled. "
            "Check the handover before acting on them)")


def operator_last_lines(words: list[tuple[str, str]], left_out: int, plain: Callable[[str], str],
                        note: str | None = None) -> list[str]:
    """The `<operator-last>` element (newest first, each made `plain` so it cannot close the envelope). → [] when there
    are no words (= no element)."""
    if not words:
        return []
    said = [f'<said at="{_local(time)}">\n{plain(text)}\n</said>' for time, text in words]
    tail = [f"({left_out} older prompts left out by the caps)"] if left_out else []
    tail += [note] if note else []
    return [f'<{TAG} order="newest first">', *said, *tail, f"</{TAG}>"]


def operator_last(session_id: str, record: Path | None) -> list[str]:
    """The `<operator-last>` lines for the conversation of tab `session_id` kept in `record`."""
    from backend._common import config  # noqa: PLC0415  (= read at the call, as the config may be read again)
    from backend.terminal.tab_memo import tier_folder  # noqa: PLC0415
    words = operator_words(record) + (queued_words(record) if record is not None else [])
    if record is None or not words:
        return []
    marks: dict[str, bool | None] = {}
    note = None
    try:
        folder = tier_folder(session_id)
        if keeps_closes(folder):
            marks = close_marks(folder, session_id, record.stem)
            note = marks_note(marks)
    except ValueError:
        logger.warning("rollover: the tier folder of the tab could not be told, no mark read: session=%s", session_id)
    settled = {time for time, is_settled in marks.items() if is_settled}
    unread = sum(is_settled is None for is_settled in marks.values())
    logger.log(logging.WARNING if note else logging.INFO,
               "rollover: close marks session=%s numbered=%d settled=%d unread=%d", session_id, len(marks), len(settled),
               unread)
    caps = config.OPERATOR_LAST
    count, size = caps.get("max_count"), caps.get("max_bytes")
    taken, left_out = carried(words, settled, count if isinstance(count, int) and count > 0 else MAX_COUNT,
                              size if isinstance(size, int) and size > 0 else MAX_BYTES)
    from backend.routes.rollover import _plain  # noqa: PLC0415  (= the same escaping as the rest of the envelope)
    return operator_last_lines(taken, left_out, _plain, note)
