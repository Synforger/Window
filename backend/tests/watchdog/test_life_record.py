"""The backend's record of its own process: a start keeps the stop signal of the process right before it and no older one."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend.watchdog.backend_life import BackendLife, ProcessStop
from backend.watchdog.life_record import life_file_in, life_recorded, load_life, save_start, save_stop

AT = 1_800_000_000.0


@pytest.fixture
def life_file(tmp_path: Path) -> Path:
    return life_file_in(tmp_path)


def test_the_running_process_is_recorded_and_the_call_it_gives_records_the_stop(life_file):
    with life_recorded(life_file) as record_stop:
        assert load_life(life_file) == BackendLife(pid=os.getpid())
        record_stop()
    assert load_life(life_file).stopping_at is not None


def test_a_start_after_a_stop_signal_keeps_that_stop(life_file):
    save_start(life_file, pid=100)
    save_stop(life_file, pid=100, now=AT)
    assert load_life(life_file) == BackendLife(pid=100, stopping_at=AT)
    save_start(life_file, pid=200)
    assert load_life(life_file) == BackendLife(pid=200, previous_stop=ProcessStop(pid=100, at=AT))


def test_a_start_after_a_process_that_ended_without_a_signal_keeps_no_older_stop(life_file):
    save_start(life_file, pid=100)
    save_stop(life_file, pid=100, now=AT)
    save_start(life_file, pid=200)
    save_start(life_file, pid=300)  # 200 crashed
    assert load_life(life_file) == BackendLife(pid=300)


def test_a_stop_does_not_write_over_the_record_of_another_process(life_file):
    save_start(life_file, pid=200)
    save_stop(life_file, pid=100, now=AT)
    assert load_life(life_file) == BackendLife(pid=200)


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"pid": 1}', '{"pid": "x", "stopping_at": null, "previous_stop": null}'])
def test_a_broken_record_is_no_record(life_file, text):
    life_file.parent.mkdir(parents=True)
    life_file.write_text(text)
    assert load_life(life_file) is None


def test_a_record_that_cannot_be_written_stops_nothing(tmp_path, caplog):
    blocked = tmp_path / "a-file"
    blocked.write_text("")
    save_start(life_file_in(blocked), pid=100)
    assert "could not be written" in caplog.text
