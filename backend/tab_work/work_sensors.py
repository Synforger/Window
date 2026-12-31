"""Reads one tab and answers whether it goes on by itself (`work_judgement.py`). Blocking (process table, files);
callers on the event loop run it in a thread. For the patrol of the Deck's run rows."""
from __future__ import annotations

import time

from backend._common import config as _config
from backend._common.state import sessions_meta
from backend.sleep.sleep_sensors import gather
from backend.tab_work.work_judgement import WorkReading, WorkState, judge_work, local_tab_id


def read_work(tab_id: str, recent_minutes: int) -> WorkReading:
    """What the tab `tab_id` does, and whether it did something within `recent_minutes`. A tab of this machine that is
    asleep or not there any more runs no claude and does nothing. A child tab is a tab of its own: ask for it too."""
    local = local_tab_id(tab_id, _config.MACHINE_NAME)
    if local is None:
        return WorkReading(WorkState.UNKNOWN)
    tab = sessions_meta.get(local)
    if tab is None or tab.sleep is not None:
        return WorkReading(WorkState.IDLE)
    return judge_work(gather(local, recent_minutes, read_all=True), recent_minutes, time.time())
