"""Which repositories left behind are shown (= `backend/peer_update/stalled_line.py`): the line of a failure and of a
wait, and their order. The time is handed in."""
from __future__ import annotations

import pytest

from backend.peer_update.stalled_line import over_line
from backend.peer_update.stalled_record import Stalled

NOW = 1_800_000_000.0
HOUR = 3600


def _behind(repo: str, why: str, seconds: float) -> Stalled:
    return Stalled(repo, why, "unused", NOW - seconds, 3)


@pytest.mark.parametrize("why", ["ci-red", "fetch-failed", "build-failed", "local-changes", "a-word-made-later"])
def test_a_failure_is_shown_from_one_hour(why):
    assert over_line([_behind("tool", why, HOUR - 1)], now=NOW) == []
    assert [s.repo for s in over_line([_behind("tool", why, HOUR)], now=NOW)] == ["tool"]


@pytest.mark.parametrize("why", ["ci-pending", "restart-waiting"])
def test_a_wait_is_shown_from_three_hours(why):
    assert over_line([_behind("tool", why, 3 * HOUR - 1)], now=NOW) == []
    assert [s.repo for s in over_line([_behind("tool", why, 3 * HOUR)], now=NOW)] == ["tool"]


def test_the_longest_behind_comes_first():
    stalled = [_behind("new", "ci-red", 2 * HOUR), _behind("old", "ci-pending", 9 * HOUR),
               _behind("middle", "diverged", 5 * HOUR)]
    assert [s.repo for s in over_line(stalled, now=NOW)] == ["old", "middle", "new"]
