"""Writes a sample file for `CPC_LOAD_SAMPLE_FILE` from this machine's real process table, for the scenario of the load
watch (`scenarios/_golden/load-watch.spec.js`): only the processes of the given tabs are kept, and the given 1-minute
load and memory pressure stand for the real ones, so the bundles are real processes while the machine is not really loaded.

    python load_sample.py <out file> <1-minute load> <memory pressure> [<tab id> ...]

The file is written next to its place and moved over it, so the backend, which reads it at every look, never reads
half of one.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from backend.machine_load.machine_sample import SAMPLE_FILE_ENV, read_cwds, read_sample  # noqa: E402


def main(argv: list[str]) -> int:
    """Measure and write the sample (see the module docstring)."""
    out, load1, pressure, tabs = Path(argv[0]), float(argv[1]), int(argv[2]), set(argv[3:])
    os.environ.pop(SAMPLE_FILE_ENV, None)
    sample = read_sample()
    rows = [asdict(row) for row in sample.processes if row.tab in tabs]
    cwds = read_cwds([row["pid"] for row in rows])
    body = {"load": [load1, load1, load1], "cores": sample.cores, "pressure": pressure, "processes": rows,
            "cwds": {str(pid): cwd for pid, cwd in cwds.items()}}
    written = out.with_name(out.name + ".tmp")
    written.write_text(json.dumps(body), encoding="utf-8")
    os.replace(written, out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
