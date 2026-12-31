"""The mark of a tab whose next conversation is to be a new one: written before the old claude is ended (the restart,
the rollover), so that a backend that stops between the two neither reopens the conversation that was left behind nor
loses the words the new one opens with (`terminal/new_conversation.py`).

Stored in `session_meta.json` as the tab's `new_conversation`; an older version of the client does not know the field and
drops it when it reads the file, which leaves the tab as it was before the field.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NewConversationMark:
    """`first_message` is what the new conversation opens with (a rollover's handover), None when the next message to
    the tab opens it (a restart)."""
    first_message: str | None = None

    def to_dict(self) -> dict:
        return {"first_message": self.first_message}

    @classmethod
    def from_dict(cls, raw: object) -> "NewConversationMark | None":
        """The mark stored in `session_meta.json`, None when the entry holds none or a malformed one. A mark whose text
        cannot be read stays a mark: the conversation left behind is not reopened either way."""
        if not isinstance(raw, dict):
            return None
        first_message = raw.get("first_message")
        return cls(first_message=first_message if isinstance(first_message, str) and first_message else None)
