"""The live tail reads a record as soon as the file says it changed: `monitor_all_sessions_loop` run whole, over real files
and the real file watch. A scenario that must not be helped by the looks on the period makes the period far longer than it
waits.
"""
import asyncio
import os
import time

import pytest

import backend.jsonl.routes as jr
from backend.tests.async_run import run

LONG_PERIOD_SEC = 60.0   # a look on the period never comes within a scenario
DEADLINE_SEC = 10.0      # how long a loaded machine is given for what should come at once
SETTLE_SEC = 1.5         # the loop has gone to sleep for the period it reads


class Tail:
    """The tabs of a scenario with their records, and the lines the loop handed on, in the order it did."""

    def __init__(self, state, monkeypatch, root):
        self.state, self.monkeypatch, self.root = state, monkeypatch, root
        self.records = {}
        self.lines = []
        self.told = set()   # the paths the watch told the loop of
        drain = jr._drain_watch_signals_to_state

        def noting(*args):
            self.told.update(jr._watch_signal_paths)
            return drain(*args)
        monkeypatch.setattr(jr, "_drain_watch_signals_to_state", noting)
        monkeypatch.setattr(jr, "_latest_jsonl", lambda sid: self.records.get(sid))
        monkeypatch.setattr(jr, "_process_new_lines", lambda sid, rows: self.lines.extend((sid, raw) for raw, _ in rows))
        jr._watch_signal_paths.clear()

    def open(self, sid, folder, *lines):
        directory = self.root / folder
        directory.mkdir(exist_ok=True)
        self.records[sid] = directory / f"{sid}.jsonl"
        self.records[sid].write_text("")
        self.write(sid, *lines)
        self.state.sessions_meta[sid] = object()

    def write(self, sid, *lines):
        with self.records[sid].open("a") as record:
            record.write("".join(f"{line}\n" for line in lines))

    def of(self, sid):
        return [line for owner, line in self.lines if owner == sid]

    async def until(self, condition, what):
        deadline = time.monotonic() + DEADLINE_SEC
        while not condition():
            assert time.monotonic() < deadline, f"not within {DEADLINE_SEC:.0f} s: {what} (read so far: {self.lines})"
            await asyncio.sleep(0.01)

    async def until_watched(self, sid):
        """Until the watch tells of a change in the folder of `sid`, however long the machine takes to put it up."""
        probe = self.records[sid].parent / "probe"

        def told_of_it():
            probe.write_text(probe.read_text() + "." if probe.exists() else ".")
            return probe.resolve() in self.told
        await self.until(told_of_it, f"a word of the watch about the folder of {sid}")

    async def stop_looking_on_the_period(self):
        for sid in self.records:
            await self.until_watched(sid)
        self.monkeypatch.setattr(jr, "POLL_INTERVAL", LONG_PERIOD_SEC)
        await asyncio.sleep(SETTLE_SEC)

    def watching(self, scenario):
        async def whole():
            monitor = asyncio.create_task(jr.monitor_all_sessions_loop())
            try:
                await scenario()
            finally:
                monitor.cancel()
                await asyncio.gather(monitor, return_exceptions=True)
        run(whole())


@pytest.fixture
def tail(isolated_state, monkeypatch, tmp_path):
    return Tail(isolated_state, monkeypatch, tmp_path.resolve())


def test_a_change_of_a_record_is_read_without_waiting_for_the_period(tail):
    tail.open("ses_a", "one", "first")

    async def scenario():
        await tail.until(lambda: tail.of("ses_a") == ["first"], "the line there at the start")
        await tail.stop_looking_on_the_period()
        tail.write("ses_a", "second")
        await tail.until(lambda: tail.of("ses_a") == ["first", "second"], "the line written while the loop sleeps")
    tail.watching(scenario)


def test_a_record_in_a_folder_that_came_later_is_told_of_by_the_watch(tail):
    tail.open("ses_a", "one", "first")

    async def scenario():
        await tail.until(lambda: tail.of("ses_a") == ["first"], "the first tab")
        await tail.until_watched("ses_a")
        tail.open("ses_b", "two", "first of b")
        await tail.until(lambda: tail.of("ses_b") == ["first of b"], "the tab that came later")
        await tail.until_watched("ses_b")
    tail.watching(scenario)


def test_a_record_reached_through_a_link_is_woken_by_the_change_of_the_file_it_is(tail):
    (tail.root / "real").mkdir()
    os.symlink(tail.root / "real", tail.root / "link")
    tail.open("ses_a", "link", "first")

    async def scenario():
        await tail.until(lambda: tail.of("ses_a") == ["first"], "the line there at the start")
        await tail.stop_looking_on_the_period()
        tail.write("ses_a", "second")
        await tail.until(lambda: tail.of("ses_a") == ["first", "second"], "the line written through the link")
    tail.watching(scenario)


def test_each_line_is_handed_on_once_and_in_order_through_half_lines_and_a_new_record(tail):
    tail.open("ses_a", "one", "1")

    async def scenario():
        await tail.until(lambda: tail.of("ses_a") == ["1"], "the start")
        await tail.until_watched("ses_a")
        for number in range(2, 30):
            with tail.records["ses_a"].open("a") as record:
                record.write(str(number)[:1])
                record.flush()
                await asyncio.sleep(0.005)
                record.write(f"{str(number)[1:]}\n")
            await asyncio.sleep(0.01)
        await tail.until(lambda: len(tail.of("ses_a")) >= 29, "the written lines")
        tail.records["ses_a"] = tail.root / "one" / "next.jsonl"
        tail.records["ses_a"].write_text("30\n31\n")
        await tail.until(lambda: len(tail.of("ses_a")) >= 31, "the lines of the new record")
        await asyncio.sleep(SETTLE_SEC)
        assert tail.of("ses_a") == [str(number) for number in range(1, 32)]
    tail.watching(scenario)


def _signals_without_pause(tail, monkeypatch, sid):
    """A watch that says without a pause that the record of `sid` changed, in the place of the real one."""
    async def chattering(wake, folders, folders_grown):
        while True:
            jr._watch_signal_paths.add(tail.records[sid])
            wake.set()
            await asyncio.sleep(0.01)
    monkeypatch.setattr(jr, "_watch_jsonl_paths_loop", chattering)


def test_a_tab_that_is_written_without_a_pause_does_not_hold_back_the_others_looks(tail, monkeypatch):
    tail.open("ses_busy", "one", "first")
    tail.open("ses_quiet", "one", "first")
    _signals_without_pause(tail, monkeypatch, "ses_busy")

    async def scenario():
        await tail.until(lambda: len(tail.lines) == 2, "the start")
        tail.write("ses_quiet", "second")   # nothing tells of this one
        await tail.until(lambda: tail.of("ses_quiet") == ["first", "second"], "the look on the period")
    tail.watching(scenario)


def test_signals_do_not_make_a_failing_tab_be_tried_more_often(tail, monkeypatch):
    tail.open("ses_broken", "one", "first")
    _signals_without_pause(tail, monkeypatch, "ses_broken")
    tries = []

    async def breaking(sid, tstate, now_mono):
        tries.append(now_mono)
        raise RuntimeError("this tab cannot be read")
    monkeypatch.setattr(jr, "_tick_sid", breaking)

    async def scenario():
        await asyncio.sleep(2.2)
        # one try on each period of half a second, the signals in between notwithstanding
        assert 1 <= len(tries) <= 5, len(tries)
    tail.watching(scenario)


def test_a_round_that_fails_before_it_reads_is_not_tried_again_without_a_sleep(tail, monkeypatch):
    tail.open("ses_a", "one", "first")
    rounds = []

    async def silent(wake, folders, folders_grown):
        await asyncio.Event().wait()

    def breaking(*_args):
        rounds.append(1)
        if len(rounds) > 50:
            raise asyncio.CancelledError   # a loop that never sleeps would hold the test for good
        raise RuntimeError("the signals cannot be read")
    monkeypatch.setattr(jr, "_watch_jsonl_paths_loop", silent)
    monkeypatch.setattr(jr, "_drain_watch_signals_to_state", breaking)

    async def scenario():
        await tail.until(lambda: len(rounds) >= 2, "the second round")
        assert len(rounds) <= 50
    tail.watching(scenario)
