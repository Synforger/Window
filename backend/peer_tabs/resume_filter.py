"""Where a tab's conversation is taken up again after the stream from the other machine was cut, so that no row is
missing and none comes twice. Pure: it only counts. Used by `screen_follow.py`, one for each tab a screen follows.

A frame's position is the end of the record row it came from, and one row can be several events with one position.
"""
from __future__ import annotations


class ResumeFilter:
    """The positions of one followed tab."""

    def __init__(self, start: int | None) -> None:
        self._start = start
        self._last: int | None = None
        self._count_at_last = 0
        self._to_skip: int | None = None

    @property
    def resume_from(self) -> int | None:
        """The offset to subscribe from: just before the last row that came, since not all of its events may have."""
        return self._start if self._last is None else max(self._last - 1, 0)

    def restart(self) -> None:
        """The stream is opened again: what comes first repeats what has already come."""
        self._to_skip = None if self._last is None else self._count_at_last

    def admit(self, position: int | None, event_type: str | None) -> bool:
        """Whether the screen has not had this frame yet."""
        if position is None:
            # The screen is told to read the history again: nothing after it is a repeat.
            if event_type == "history_refetch":
                self._to_skip = None
            return True
        if self._to_skip is not None and self._last is not None:
            if position < self._last:
                return False
            if position == self._last and self._to_skip > 0:
                self._to_skip -= 1
                return False
            if position > self._last:
                self._to_skip = None
        if position == self._last:
            self._count_at_last += 1
        elif self._last is None or position > self._last:
            self._last, self._count_at_last = position, 1
        return True
