"""The mark of a child whose task has not reached it comes off when the task, or a message of its parent, goes into its
terminal (`terminal/first_task.py`), by each way a text goes in."""
from __future__ import annotations

import asyncio

import pytest

import backend.routes.agent_messages as agent_messages
import backend.terminal.first_message as fm
import backend.terminal.receipt as receipt
from backend._common.state import SessionDef
from backend._internal.stop_signal import BackendStopping
from backend.terminal import first_task, input_ready

TASK = "<agent-message from=\"lead\">\n<child-start>\ntier=normal\n</child-start>\n\nbuild it\n</agent-message>"
PLAIN = "<agent-message from=\"lead\">\nhere is the task\n</agent-message>"


@pytest.fixture
def child(isolated_state):
    isolated_state.sessions_meta["ses_c"] = SessionDef(id="ses_c", agent_id="agent_a", title="parser", created_at=1,
                                                       parent_id="ses_p", child=True, task_owed=True)
    return isolated_state.sessions_meta["ses_c"]


@pytest.mark.parametrize("text, sender, owed", [
    (TASK, None, False),            # the task itself
    (PLAIN, "ses_p", False),        # the parent hands it over afterwards
    (PLAIN, "ses_other", True),     # another tab's message is not the task
    (PLAIN, None, True),            # nor is the client's or the operator's
])
def test_which_text_settles_the_mark(child, text, sender, owed):
    first_task.settle_by_message("ses_c", text, sender)
    assert child.task_owed is owed


@pytest.mark.parametrize("answer, owed", [
    ({"ok": True}, False),
    ({"ok": True, "held": "window"}, True),             # kept while a window is open: not in the terminal yet
    ({"ok": False, "reason": "not_ready"}, True),
])
def test_a_message_delivered_to_the_tab_settles_it(child, monkeypatch, answer, owed):
    async def typed(_sid, _text, **_):
        return receipt.Taken(receipt.Stage.DELIVERED if answer["ok"] else receipt.Stage.NOT_TYPED, answer)

    monkeypatch.setattr(agent_messages, "type_and_confirm", typed)
    asyncio.run(agent_messages.deliver_staged("ses_c", PLAIN, False, sender="ses_p"))
    assert child.task_owed is owed


@pytest.mark.parametrize("stage, owed", [(receipt.Stage.DELIVERED, False), (receipt.Stage.NOT_TYPED, True)])
def test_a_task_kept_behind_another_launch_settles_it_once_typed(child, monkeypatch, stage, owed):
    async def typed(_sid, _text, **_):
        return receipt.Taken(stage, {"ok": stage is receipt.Stage.DELIVERED})

    async def screen(_sid):
        return True

    monkeypatch.setattr(receipt, "deliver_to_woken", typed)
    monkeypatch.setattr(receipt, "wait_for_claude_screen", screen)
    input_ready.forget("ses_c")

    async def run():
        fm._hold("ses_c", fm._Held(TASK, None, None))
        await fm._typers["ses_c"]

    asyncio.run(run())
    assert child.task_owed is owed


@pytest.mark.parametrize("stop, owed", [
    (BackendStopping, False),               # typed, the stop ended the wait for its row: not to be typed again
    (receipt.StoppedBeforeTyping, True),    # nothing typed: still to be handed over
])
def test_a_stop_while_a_kept_task_is_typed(child, monkeypatch, stop, owed):
    async def typed(_sid, _text, **_):
        raise stop

    async def screen(_sid):
        return True

    monkeypatch.setattr(receipt, "deliver_to_woken", typed)
    monkeypatch.setattr(receipt, "wait_for_claude_screen", screen)
    input_ready.forget("ses_c")

    async def run():
        fm._hold("ses_c", fm._Held(TASK, None, None))
        await fm._typers["ses_c"]

    asyncio.run(run())
    fm._held.pop("ses_c", None)
    assert child.task_owed is owed
