"""The state of the turn that reads some words, as the rows after them tell it: its last answer, and whether it is over, followed by another turn or
broken off. Reads no file. Used by `doors/talk_turn.py`, which says what goes on over a turn and what breaks it.
"""
from __future__ import annotations

from typing import Any

from backend.fork.fork import is_limit_stop_row
from backend.jsonl.jsonl_predicates import (CLIENT_NOTICE_OPENING, INTERRUPT_USER_RE, TERMINAL_COMMAND_RE, blocks_text, is_api_error_resume,
                                            is_meta, is_user_prompt, queued_prompt_text, unwrap_pasted)
from backend.sleep.record_facts import LIMIT_REACHED_NOTICE, limit_notice_of

#: The words of Claude Code's notice that the continuation it booked at a limit will not come
CANCELLED_WORDS = "continue cancelled"
#: The `stop_reason` of the answer that ends a turn
ENDING_STOP_REASONS = ("end_turn", "stop_sequence")


class TurnState:
    """The turn that reads some words, taken row by row from the row that holds them."""

    def __init__(self) -> None:
        self.reply = ""
        self.answer_id: str | None = None
        self.is_running = True
        self.is_ended = False
        self.is_limited = False
        self.is_followed = False
        self.is_broken = False

    @property
    def is_closed(self) -> bool:
        return self.is_followed or self.is_broken

    def take(self, row: dict) -> None:
        kind = row.get("type")
        if kind == "assistant":
            self._take_answer(row)
        elif kind == "user":
            self._take_user(row)
        elif kind == "system":
            if limit_notice_of(row) == LIMIT_REACHED_NOTICE:
                self.is_limited, self.is_running, self.is_ended = True, False, False
            elif self.is_limited and CANCELLED_WORDS in str(row.get("content") or ""):
                self.is_broken = True
        elif kind == "attachment" and queued_prompt_text(row) is not None:
            self.is_limited = False

    def _take_answer(self, row: dict) -> None:
        if is_limit_stop_row(row):
            self.is_limited, self.is_running, self.is_ended = True, False, False
            return
        if row.get("isApiErrorMessage") is True:
            self.is_running, self.is_ended = False, True
            return
        message = row.get("message") or {}
        content: Any = message.get("content")
        text = blocks_text(content).strip()
        if text:
            same = message.get("id") is not None and message.get("id") == self.answer_id
            self.reply = f"{self.reply}\n{text}" if same else text
            self.answer_id = message.get("id")
        calls = isinstance(content, list) and any(isinstance(block, dict) and block.get("type") == "tool_use" for block in content)
        if not text and not calls and message.get("stop_reason") is None:
            return      # a row that only thinks says nothing of where the turn is
        self.is_running = calls or message.get("stop_reason") == "tool_use"
        self.is_ended = not self.is_running and message.get("stop_reason") in ENDING_STOP_REASONS
        self.is_limited = False

    def _take_user(self, row: dict) -> None:
        content = (row.get("message") or {}).get("content")
        text = blocks_text(content)
        if INTERRUPT_USER_RE.match(text):
            self.is_broken = True
        elif isinstance(content, list) and any(isinstance(block, dict) and block.get("type") == "tool_result" for block in content):
            self.is_running, self.is_ended = True, False
        elif is_meta(row):
            self.is_running, self.is_ended, self.is_limited = True, False, False
        elif not is_user_prompt(row) or TERMINAL_COMMAND_RE.match(text):
            return
        elif self.is_limited or _carries_on(text):
            self.is_running, self.is_ended, self.is_limited = True, False, False
        elif not self.is_running:
            self.is_followed = True


def _carries_on(text: str) -> bool:
    """Whether a prompt is the client's own that takes up a turn that was stopped (a limit that reset, a move of account, an error of the API)."""
    return is_api_error_resume(text) or unwrap_pasted(text).lstrip().startswith(CLIENT_NOTICE_OPENING)
