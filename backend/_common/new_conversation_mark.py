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
    the tab opens it (a restart).

    The rest tells of the tries of a patrol to start it with those words (`lost_resume/`):
    tries:            how many times it set about it, written before each
    first_tried_at, tried_at: when the first and the last of them began (epoch seconds, None = never)
    gave_up:          the tries are over and someone was told; the words stay for the next message to open with
    operator_told_at: when the push that says so was started (None = not yet), written before it
    """
    first_message: str | None = None
    tries: int = 0
    first_tried_at: float | None = None
    tried_at: float | None = None
    gave_up: bool = False
    operator_told_at: float | None = None

    def to_dict(self) -> dict:
        return {"first_message": self.first_message, "tries": self.tries, "first_tried_at": self.first_tried_at,
                "tried_at": self.tried_at, "gave_up": self.gave_up, "operator_told_at": self.operator_told_at}

    @classmethod
    def from_dict(cls, raw: object) -> "NewConversationMark | None":
        """The mark stored in `session_meta.json`, None when the entry holds none or a malformed one. A mark whose text
        cannot be read stays a mark: the conversation left behind is not reopened either way."""
        if not isinstance(raw, dict):
            return None
        first_message, tries = raw.get("first_message"), raw.get("tries")
        return cls(first_message=first_message if isinstance(first_message, str) and first_message else None,
                   tries=tries if isinstance(tries, int) and tries > 0 else 0,
                   first_tried_at=_time_of(raw.get("first_tried_at")), tried_at=_time_of(raw.get("tried_at")),
                   gave_up=raw.get("gave_up") is True, operator_told_at=_time_of(raw.get("operator_told_at")))


def _time_of(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
