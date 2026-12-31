"""`tabs new` while the backend restarts: it asks again with the same request, and says what to do when it cannot hand
the task over (`cli/child_open.py`); `tabs children` marks a child whose task has not reached it."""

from backend.tests.cli.tabs_harness import backend, family, lines_by_tab, tabs  # noqa: F401 (= the fixtures)

CHILD = {"id": "ses_new", "child": True, "parent_id": "ses_parent"}
STOPPING = (503, {"detail": {"code": "child_session_backend_stopping", "message": "stopping"}})


def _task(tmp_path):
    task = tmp_path / "task.txt"
    task.write_text("fix the parser\n", encoding="utf-8")
    return str(task)


def test_new_asks_again_with_the_same_request_until_the_backend_takes_the_task(tabs, tmp_path):
    tabs.backend.answers["children-in-turn"] = [
        None,                                                                   # the connection is cut
        STOPPING,                                                               # nothing was made
        (200, {**CHILD, "started": False, "stopping": True, "task_owed": True}),  # made, the stop kept the task from it
        (200, {**CHILD, "started": True, "task_owed": False}),
    ]
    assert tabs.run("new", "parser", _task(tmp_path)) == 0, tabs.err
    calls = tabs.backend.called("POST", "/sessions/ses_parent/children")
    assert len(calls) == 4
    assert len({call["form"]["request_id"] for call in calls}) == 1
    assert "立てました: ses_new (parser)" in tabs.out and "渡っていません" not in tabs.out
    assert "fix the parser" in (tabs.agent / "pages/ses_new/memo.md").read_text(encoding="utf-8")


def test_each_new_is_a_request_of_its_own(tabs, tmp_path):
    ids = []
    for _ in range(2):
        assert tabs.run("new", "parser", _task(tmp_path)) == 0
        [call] = tabs.backend.called("POST", "/sessions/ses_parent/children")
        ids.append(call["form"]["request_id"])
    assert ids[0] != ids[1]


def test_a_child_that_did_not_get_its_task_is_told_with_the_command_that_hands_it_over(tabs, tmp_path):
    tabs.backend.answers["children-in-turn"] = [(200, {**CHILD, "started": False, "stopping": False, "task_owed": True})]
    task = _task(tmp_path)
    assert tabs.run("new", "parser", task) == 0
    assert len(tabs.backend.called("POST", "/sessions/ses_parent/children")) == 1
    assert f"頼みは渡っていません。 次の一手: tabs send ses_new {task}" in tabs.out


def test_children_marks_a_child_whose_task_has_not_reached_it(family):
    family.backend.tabs[1]["task_owed"] = True
    lines = lines_by_tab(family)
    assert "← 頼みが渡っていない (tabs send ses_a <本文の file>)" in lines["ses_a"]
    assert "頼みが渡っていない" not in lines["ses_b"]
    family.run("children", "--summary")
    assert "children: 2 (作業中 1 / 完了 1 / 詰まり 0 / 静か 0 / 未達 1)" in family.out
