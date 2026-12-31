"""A saved tab list that cannot be read is kept aside, and the tabs come back from its copy."""
import json
import logging

import pytest

from backend._common import state

LIST_NAME = "session_meta.json"
COPY_NAME = "session_meta.backup.json"

BROKEN_CONTENTS = {
    "cut": b'[{"id": "ses_one", "agent_id": "agent_a", "ti',
    "empty": b"",
    "not_json": b"not a list",
    "not_utf8": b"\xff\xfe\x00",
    "an_object": b'{"id": "ses_one"}',
    "no_row_is_a_tab": b"[1, 2]",
}


@pytest.fixture
def saved(isolated_state, monkeypatch, tmp_path):
    """Two tabs saved in the list, as a running backend leaves it. → the folder of the list."""
    monkeypatch.setattr(state, "_agents", lambda: {"agent_a": {}})
    for sid, title in (("ses_one", "会話 1"), ("ses_two", "会話 2")):
        state.sessions_meta[sid] = state.SessionDef(id=sid, agent_id="agent_a", title=title, created_at=1)
    state.save_sessions_meta()
    return tmp_path


def kept_aside(folder):
    """The content of each file that was set aside."""
    return sorted(path.read_bytes() for path in folder.glob("*.broken-*"))


def errors(caplog):
    return [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]


@pytest.mark.parametrize("content", BROKEN_CONTENTS.values(), ids=BROKEN_CONTENTS.keys())
def test_a_list_that_cannot_be_read_is_kept_aside_and_the_copy_brings_the_tabs_back(saved, caplog, content):
    (saved / LIST_NAME).write_bytes(content)
    loaded = state._load_sessions_meta()
    assert [tab.title for tab in loaded.values()] == ["会話 1", "会話 2"]
    assert kept_aside(saved) == [content]
    assert [row["id"] for row in json.loads((saved / LIST_NAME).read_text(encoding="utf-8"))] == ["ses_one", "ses_two"]
    [line] = errors(caplog)
    assert "2 tabs restored" in line


def test_a_list_that_is_gone_while_its_copy_is_there_is_brought_back(saved, caplog):
    (saved / LIST_NAME).unlink()
    assert list(state._load_sessions_meta()) == ["ses_one", "ses_two"]
    assert (saved / LIST_NAME).is_file() and kept_aside(saved) == []
    [line] = errors(caplog)
    assert "2 tabs restored" in line


@pytest.mark.parametrize("copy", [b"cut [", None], ids=["copy_unreadable", "no_copy"])
def test_with_no_readable_copy_a_new_list_starts_and_what_was_kept_aside_stays(saved, caplog, copy):
    (saved / LIST_NAME).write_bytes(b"cut {")
    (saved / COPY_NAME).unlink()
    if copy is not None:
        (saved / COPY_NAME).write_bytes(copy)
    loaded = state._load_sessions_meta()
    assert [tab.agent_id for tab in loaded.values()] == ["agent_a"] and not {"ses_one", "ses_two"} & set(loaded)
    state.save_sessions_meta()
    assert kept_aside(saved) == sorted(filter(None, [b"cut {", copy]))
    [line] = errors(caplog)
    assert "0 tabs restored" in line


def test_the_first_start_makes_a_new_list_and_reports_nothing(isolated_state, monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(state, "_agents", lambda: {"agent_a": {}})
    assert len(state._load_sessions_meta()) == 1
    assert (tmp_path / LIST_NAME).is_file() and kept_aside(tmp_path) == [] and errors(caplog) == []


BAD_ROWS = {
    "not_an_object": 7,
    "no_id": {"agent_id": "agent_a"},
    "id_is_not_text": {"id": ["x"], "agent_id": "agent_a"},
    "agent_is_not_text": {"id": "ses_bad", "agent_id": ["agent_a"]},
    "agent_not_configured": {"id": "ses_bad", "agent_id": "agent_gone"},
    "time_is_not_a_number": {"id": "ses_bad", "agent_id": "agent_a", "created_at": "yesterday"},
}


@pytest.mark.parametrize("bad", BAD_ROWS.values(), ids=BAD_ROWS.keys())
def test_one_bad_row_is_left_out_alone_and_the_whole_list_is_kept_aside(saved, bad):
    path = saved / LIST_NAME
    rows = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps([rows[0], bad, rows[1]]), encoding="utf-8")
    before = path.read_bytes()
    assert list(state._load_sessions_meta()) == ["ses_one", "ses_two"]
    assert kept_aside(saved) == [before]


def test_a_copy_that_cannot_be_written_does_not_fail_the_write_of_the_list(saved, caplog):
    (saved / COPY_NAME).unlink()
    (saved / COPY_NAME).mkdir()
    state.sessions_meta["ses_one"].title = "renamed"
    state.save_sessions_meta()
    assert json.loads((saved / LIST_NAME).read_text(encoding="utf-8"))[0]["title"] == "renamed"
    assert len(errors(caplog)) == 1
