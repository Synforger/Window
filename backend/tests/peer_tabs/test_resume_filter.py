"""Taking a conversation up again after a cut: from the last row, without the events that already came."""
from backend.peer_tabs.resume_filter import ResumeFilter


def test_the_row_the_cut_fell_in_is_completed_and_nothing_comes_twice():
    followed = ResumeFilter(10)
    assert followed.resume_from == 10
    assert [followed.admit(position, "x") for position in (100, 200)] == [True, True]
    followed.restart()
    assert followed.resume_from == 199
    # the last row again: its first event has come, its second has not
    assert [followed.admit(position, "x") for position in (200, 200, 300)] == [False, True, True]


def test_a_cut_during_a_repeat_skips_all_that_came():
    followed = ResumeFilter(None)
    for position in (100, 200, 200):
        followed.admit(position, "x")
    followed.restart()
    assert followed.admit(100, "x") is False  # a window that starts earlier repeats older rows
    followed.restart()
    assert [followed.admit(200, "x") for _ in range(3)] == [False, False, True]


def test_after_a_call_to_read_the_history_again_nothing_is_a_repeat():
    followed = ResumeFilter(None)
    followed.admit(500, "x")
    followed.restart()
    assert followed.admit(None, "history_refetch") is True
    assert followed.admit(100, "x") is True
