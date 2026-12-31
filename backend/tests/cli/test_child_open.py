"""How long `tabs new` goes on asking for a child, and what it answers with when it gives up (`cli/child_open.py`)."""

from backend.cli import child_open

CHILD = {"id": "ses_new", "started": False, "stopping": True}
GONE = (0, {"detail": {"message": "refused"}})


class _Clock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _ask(answers: list):
    clock = _Clock()
    asked: list[float] = []

    def post():
        asked.append(clock.now)
        return answers[min(len(asked), len(answers)) - 1]

    return child_open.open_child(post, sleep=clock.sleep, clock=lambda: clock.now), asked


def test_a_backend_that_stays_away_is_asked_for_a_bounded_time():
    answer, asked = _ask([GONE])
    assert answer == GONE and asked[-1] >= child_open.WAIT_FOR_SEC
    assert len(asked) == child_open.WAIT_FOR_SEC / child_open.LOOK_EVERY_SEC + 1


def test_a_child_that_was_made_is_not_forgotten_when_the_backend_goes_away():
    answer, _ = _ask([(200, CHILD), GONE])
    assert answer == (200, CHILD)


def test_a_refusal_is_answered_at_once():
    refusal = (409, {"detail": {"code": "child_session_limit"}})
    answer, asked = _ask([refusal])
    assert answer == refusal and len(asked) == 1


def test_the_next_step_names_the_command():
    assert child_open.next_step("ses_new", "/a/task.txt") == "次の一手: tabs send ses_new /a/task.txt"
    assert "tabs children" in child_open.next_step(None, "/a/task.txt")


def test_it_goes_on_while_the_task_is_only_kept_in_memory():
    kept = (200, {"id": "ses_new", "started": True, "task_owed": True})
    typed = (200, {"id": "ses_new", "started": True, "task_owed": False})
    answer, asked = _ask([kept, kept, typed])
    assert answer == typed and len(asked) == 3


def test_the_line_about_a_child_says_whether_its_task_is_in():
    assert child_open.missed_line({"id": "s", "started": True}, "f") == ""
    assert "渡っていません。 次の一手: tabs send s f" in child_open.missed_line({"id": "s", "started": False}, "f")
    assert "tabs send s f" in child_open.missed_line({"id": "s", "started": True, "task_owed": True}, "f")
