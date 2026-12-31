"""Whether a tab goes on by itself."""
from backend.tab_work.work_judgement import WorkReading, WorkState
from backend.tab_work.work_sensors import read_work

__all__ = ["WorkReading", "WorkState", "read_work"]
