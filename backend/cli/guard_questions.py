"""The questions the client asks the guard (its `peers.py`): whether a viewer knows what a conversation has read
(`--covers`), which of some folders it may be shown (`--shown-folders`) and the outward names it may be given
(`--roles`). An answer the guard does not give (it is missing, too old to know the question, too slow, or says
something that is no answer to it) counts as "may not be shown" and as "no name".

Used by `hidden_tabs.py` (`Sight`), by `remote_run.py` (what may go to another machine), and for the outward names by `tabs.py`, the load watch
(`backend/machine_load/reader_masks.py`) and the notice of a closed tier (`backend/tier_close/summary_notice.py`).

It is a file of its own, apart from the judgement in `hidden_tabs.py`, because the guard stops a program that loads a
single file holding both the path of its tool and that judgement, taking it for one that writes into the guard's own
clone. For the same reason each list of arguments is written inside its `subprocess.run`, not kept in a variable.
"""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

#: The guard's tool for questions about what a session may be told
PEERS = Path.home() / ".git-hooks/agent-hooks/claude-code/peers.py"
#: How long one question about what a viewer may see may take before it counts as not answered
GUARD_ASK_TIMEOUT_SEC = 30
#: How long the question about the outward names may take (= a guard that cannot answer holds up no listing or send)
OUTWARD_NAMES_TIMEOUT_SEC = 30


def covers(mine: str, conversation: str) -> bool:
    """Whether the viewer (claude session `mine`) knows every boundary `conversation` has read."""
    if not PEERS.is_file():
        return False
    try:
        done = subprocess.run([sys.executable, str(PEERS), "--to", mine, "--covers", conversation],
                              capture_output=True, timeout=GUARD_ASK_TIMEOUT_SEC)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def shown_folders(mine: str, folders: Sequence[str]) -> set[str]:
    """Those of `folders` (absolute paths) that the viewer (claude session `mine`; empty: a reader that has read no
    boundary) may be shown, asked in one question. None of them when the guard does not answer."""
    # The question holds one folder a line, so a folder with a line break in its name cannot be asked about.
    asked = [folder for folder in folders if "\n" not in folder]
    if not asked or not PEERS.is_file():
        return set()
    try:
        done = subprocess.run([sys.executable, str(PEERS), "--to", mine, "--shown-folders"],
                              input="".join(f"{folder}\n" for folder in asked).encode("utf-8"),
                              capture_output=True, timeout=GUARD_ASK_TIMEOUT_SEC)
        answered = {line for line in done.stdout.decode("utf-8").split("\n") if line}
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return set()
    # A line that is none of the folders asked: this is no answer to the question, so nothing of it is trusted.
    if done.returncode != 0 or not answered <= set(asked):
        return set()
    return answered


def ask_outward_names(folder: Path | None, session: str | None) -> dict[str, str]:
    """見る側のタブ (= 階層の folder `folder`、 claude の session `session`) に見せてよい外向きの名前を、 番人の
    `--roles` に訊く。 → 外向きの名前 → その名前の階層の folder (実体の path)。 番人が無い・`--roles` を知らない
    (= exit が 0 でない)・時間切れの時は名前は無し (= 外向きの名前を知らない機械でも、 今までの動きのまま進む)。"""
    if folder is None or not PEERS.is_file():
        return {}
    try:
        done = subprocess.run([sys.executable, str(PEERS), "--roles", "--folder", str(folder),
                               *(["--session", session] if session else [])],
                              capture_output=True, text=True, errors="replace", timeout=OUTWARD_NAMES_TIMEOUT_SEC)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if done.returncode != 0:
        return {}
    names: dict[str, str] = {}
    for line in done.stdout.splitlines():
        name, tab_char, where = line.partition("\t")
        if tab_char and name.strip() and where.strip():
            names.setdefault(name.strip(), os.path.realpath(os.path.expanduser(where.strip())))
    return names
