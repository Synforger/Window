"""The mark of a tab whose claude went away in the middle of its work (`lost_resume/`): what was left undone, fixed once
when the stop is found, and how often the tab was told of it.

Stored in `session_meta.json` as the tab's `lost`; an older version of the client does not know the field and drops it
when it reads the file, which leaves the tab as it was before the stop was found.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LostTask:
    """A background task the stop took: its id, its kind and the head of what it ran."""
    id: str
    kind: str
    what: str


@dataclass(frozen=True)
class LostMark:
    """A stop that was found and is still to be told to the tab.

    claude_sid: the conversation it is of
    stop:       the uuid of the last row of what was said before the stop: the key of the stop, which opening the
                conversation again does not change
    stopped_at: the time of that row (epoch seconds)
    found_at:   when the stop was found
    tasks:      the background tasks it took
    bookings:   the wake-up and cron jobs not delivered when it was found, in words
    sent_at:    when the tab was last told (None = never)
    sent_count: how many times it was told
    operator_told_at: when the push that says the client gave up was started (None = not yet), written before it
    """
    claude_sid: str
    stop: str
    stopped_at: float
    found_at: float
    tasks: tuple[LostTask, ...] = ()
    bookings: tuple[str, ...] = ()
    sent_at: float | None = None
    sent_count: int = 0
    operator_told_at: float | None = None

    def to_dict(self) -> dict:
        return {"claude_sid": self.claude_sid, "stop": self.stop, "stopped_at": self.stopped_at,
                "found_at": self.found_at,
                "tasks": [{"id": task.id, "kind": task.kind, "what": task.what} for task in self.tasks],
                "bookings": list(self.bookings), "sent_at": self.sent_at, "sent_count": self.sent_count,
                "operator_told_at": self.operator_told_at}

    @classmethod
    def from_dict(cls, raw: object) -> "LostMark | None":
        """The mark stored in `session_meta.json`, None when the entry holds none or a malformed one."""
        if not isinstance(raw, dict):
            return None
        sid, stop, sent_at, count = raw.get("claude_sid"), raw.get("stop"), raw.get("sent_at"), raw.get("sent_count")
        stopped_at, found_at = raw.get("stopped_at"), raw.get("found_at")
        if not (isinstance(sid, str) and sid and isinstance(stop, str) and stop and _is_number(stopped_at)
                and _is_number(found_at)):
            return None
        tasks, bookings, told_at = raw.get("tasks"), raw.get("bookings"), raw.get("operator_told_at")
        return cls(
            claude_sid=sid, stop=stop, stopped_at=float(stopped_at), found_at=float(found_at),
            tasks=tuple(LostTask(str(task.get("id", "")), str(task.get("kind", "")), str(task.get("what", "")))
                        for task in (tasks if isinstance(tasks, list) else []) if isinstance(task, dict)),
            bookings=tuple(word for word in (bookings if isinstance(bookings, list) else []) if isinstance(word, str)),
            sent_at=float(sent_at) if _is_number(sent_at) else None,
            sent_count=count if isinstance(count, int) and count > 0 else 0,
            operator_told_at=float(told_at) if _is_number(told_at) else None)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)
