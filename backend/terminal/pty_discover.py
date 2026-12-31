"""tmux pane 配下の claude プロセスを探索して jsonl_watcher に登録する。

tmux session が生成されてから子 zsh / wrapper / claude が立ち上がるまで時間差があるので、
polling で claude プロセス (pid / cwd / 起動時刻) を捕まえて binding 登録する。

backend-F-24: 旧版は per-descendant で `pgrep -P` + `ps -p comm=` を呼び、 さらに見つけた
claude に対し `ps -p lstart=` + `lsof -d cwd` を別 subprocess で呼んでいた (= BFS depth 分
の `pgrep` + n 個の `ps` を毎 polling で fork)。 psutil は 1 系統に集約されるので、 全 BFS
+ start_time + cwd を Python 内で 1 ループにできる (= subprocess fork 数 大幅削減 + tight loop
の overhead 解消)。 psutil は package として既に backend env に入っている (= pyproject.toml
で固定)。

pane に claude が居るかの答えは 3 つ: 居る (True)・居ない (False)・分からない (None = tmux が答えないか、claude の
process の cwd が読めない)。起こす・打つ・
端末を消す・タブを移す呼び手は、「居ない」と分かった時だけ動き、分からなければ何もしない。読みの本体は `_read_claude` の 1 つで、
pid が要る呼び手は `look_for_claude` で pid と分かったかを 1 回で受ける。
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import psutil

from backend._common.state import sessions_overview
from backend.terminal import input_ready
from backend.terminal.tab_page import make_page
from backend.terminal.tab_tier import record_tier

# How often a send asks what a pane holds before it takes "not known" for the answer, and the wait between. One look
# gives no answer after tmux's time limit (`runner.TMUX_CMD_TIMEOUT_SEC`), and a loaded machine gives several in a row.
PANE_LOOKS = 3
LOOK_AGAIN_SEC = 0.5


async def register_claude_when_ready(
    session_id: str, max_wait: float = 8.0, interval: float = 0.5,
) -> None:
    """tmux pane の子 claude プロセスが立ち上がるのを polling で待ち、 jsonl_watcher に登録する。

    launch_alias 経由だと claude 起動まで 1-2 秒、 環境次第でもう少しかかる。
    `max_wait` 秒以内に claude プロセスが見つからなければ諦める (= 既存 zsh のみで claude
    起動しないケース等)。
    """
    import backend.jsonl.jsonl_watcher as jsonl_watcher  # noqa: PLC0415
    deadline = time.time() + max_wait
    while time.time() < deadline:
        await asyncio.sleep(interval)
        info = await asyncio.to_thread(_claude_info_in_pane, session_id)
        if info is None:
            continue
        claude_pid, start_time, cwd = info
        jsonl_watcher.register_pending(session_id, claude_pid, cwd, start_time)
        if _record_tier_and_make_page(session_id, claude_pid):
            sessions_overview.notify()
        return
    # A look at a pane nothing was typed into (a re-attach to a shell) is no wait for a launch.
    if input_ready.launching(session_id):
        input_ready.note_give_up(session_id, wait="process", waited_sec=max_wait)


class ClaudeLook(NamedTuple):
    """What one look at a tab's pane says of its claude: the pid of the one seen, and whether that is an answer
    (`is_known` False: tmux gave none, or a claude there cannot be read; `pid` is None then)."""

    pid: int | None
    is_known: bool = True

    @property
    def runs(self) -> bool | None:
        """Whether a claude runs there, None when not known."""
        return self.pid is not None if self.is_known else None


def look_for_claude(session_id: str) -> ClaudeLook:
    """Look once at a tab's pane for its claude. Blocks on tmux and the process table, so callers on the event loop run
    it in a thread."""
    return _as_look(*_read_claude(tmux_pane_pids(session_id)))


def claude_pid_in_pane(session_id: str) -> int | None:
    """The pid of the claude now running in a tab's pane, or `None` when none is seen there, also when that is not known:
    a caller that acts on there being no claude takes `look_for_claude`. Blocks, as that does."""
    return look_for_claude(session_id).pid


def _claude_info_in_pane(session_id: str) -> tuple[int, float, str] | None:
    return _read_claude(tmux_pane_pids(session_id))[0]


def _read_claude(
    pane_pids: list[int] | None, children_of: Callable[[psutil.Process], list[psutil.Process]] | None = None,
) -> tuple[tuple[int, float, str] | None, bool]:
    """The one reading of the claude under a tab's panes (`pane_pids` None = tmux gave no answer): what was found of it,
    and whether the answer is known (not when tmux was silent, or a claude is there that cannot be read)."""
    if pane_pids is None:
        return None, False
    unreadable: list[int] = []
    for pane_pid in pane_pids:
        info = _find_claude_descendant_info(pane_pid, children_of=children_of, unreadable=unreadable)
        if info is not None:
            return info, True
    return None, not unreadable


def _as_look(info: tuple[int, float, str] | None, is_known: bool) -> ClaudeLook:
    return ClaudeLook(pid=info[0] if info is not None else None, is_known=is_known)


async def refresh_tier(session_id: str) -> None:
    """Read a tab's tier again from the claude now in its pane: one that started after
    `register_claude_when_ready` stopped waiting, or that replaced the claude seen before. Called when a
    claude announces its start (the SessionStart hook)."""
    pid = await asyncio.to_thread(claude_pid_in_pane, session_id)
    if pid is not None and _record_tier_and_make_page(session_id, pid):
        sessions_overview.notify()


def _record_tier_and_make_page(session_id: str, claude_pid: int) -> bool:
    """Remember the tier of the claude now running in a tab, and give the tab its top page. True when the tier
    differs from what was known."""
    changed = record_tier(session_id, claude_pid)
    make_page(session_id)
    return changed


def tmux_pane_pids(session_id: str) -> list[int] | None:
    """指定 PWA session の tmux session に属する pane の PID 一覧。 session が無いと tmux が答えたら空、 答えが無ければ
    None。"""
    # pty_runner との循環 import を避けるため遅延 import (= 関数の最初の呼出時のみ評価)
    from backend.terminal.runner import USE_TMUX_WRAP, _run_tmux, _tmux_session_name
    if not USE_TMUX_WRAP:
        return []
    r = _run_tmux("list-panes", "-t", _tmux_session_name(session_id), "-F", "#{pane_pid}", text=True)
    if r is None:
        return None
    if r.returncode != 0:
        return []
    return [int(s) for s in r.stdout.split() if s.strip().isdigit()]


def _is_claude(proc: psutil.Process) -> bool:
    """claude のプロセスか。 プロセス名か起動時の名前 (= argv[0]) のどちらかが `claude`。

    native install の claude は実体が版番号の file (= `~/.local/share/claude/versions/2.1.283`)
    で、 プロセス名はその file 名になる (= `claude` ではない)。 `claude` と打って起動した時の
    名前は argv[0] に残るので、 そちらでも見る。
    """
    try:
        name = proc.name()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False
    if name and Path(name).name == "claude":
        return True
    try:
        argv = proc.cmdline()
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return False
    return bool(argv) and Path(argv[0]).name == "claude"


def runs_inside_another_claude(pid: int) -> bool:
    """Whether the process `pid` was started under another claude (= by a tool of the tab's own claude, which passes its
    environment, the tab's `PWA_SID` included, on to it). The tab's own claude has no claude above it: the pane starts it."""
    try:
        parents = psutil.Process(pid).parents()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False
    return any(_is_claude(parent) for parent in parents)


def _find_claude_descendant_info(
    root_pid: int, max_depth: int = 6, children_of: Callable[[psutil.Process], list[psutil.Process]] | None = None,
    unreadable: list[int] | None = None,
) -> tuple[int, float, str] | None:
    """BFS で子孫プロセスを psutil で辿り、 name() の basename == 'claude' を返す。

    返り値 = (pid, create_time, cwd)。 cwd 取得失敗 (= 権限 / プロセス即終了) は None で skip。
    旧 find_claude_descendant + process_start_time + process_cwd を 1 関数に統合
    (= backend-F-24)、 psutil の 1 系統で start_time / cwd まで一気に取る。

    `children_of` says where a process's children are read: a table read once, for a look at many panes
    (`scan_panes`). Without it each process asks the system, and each such question reads the whole table.
    The pid of a claude whose cwd cannot be read is put in `unreadable`: it is there, though nothing is returned for it.
    """
    try:
        root = psutil.Process(root_pid)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None
    queue: list[tuple[psutil.Process, int]] = [(root, 0)]
    while queue:
        proc, depth = queue.pop(0)
        if depth >= max_depth:
            continue
        try:
            children = proc.children() if children_of is None else children_of(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        for child in children:
            if _is_claude(child):
                try:
                    start_time = float(child.create_time())
                    cwd = child.cwd()
                except psutil.NoSuchProcess:
                    continue
                except (psutil.AccessDenied, OSError):
                    start_time, cwd = 0.0, ""
                if cwd:
                    return (child.pid, start_time, cwd)
                if unreadable is not None:
                    unreadable.append(child.pid)
            queue.append((child, depth + 1))
    return None


def claude_in_pane(session_id: str) -> bool | None:
    """tmux pane の子孫に claude プロセスが居るか (= 画面の真値。 backend の記憶に頼らない)。 分からなければ None。"""
    return look_for_claude(session_id).runs


async def look_until_known(look: Callable[[str], bool | None], session_id: str) -> bool | None:
    """`look(session_id)` in a thread, asked up to `PANE_LOOKS` times while it is not known. For a send, which has no
    next patrol to leave the tab to."""
    for looks_left in range(PANE_LOOKS - 1, -1, -1):
        answer = await asyncio.to_thread(look, session_id)
        if answer is not None or not looks_left:
            break
        await asyncio.sleep(LOOK_AGAIN_SEC)
    return answer


class PaneState(NamedTuple):
    """What a tab's pane holds."""

    has_session: bool
    runs_claude: bool | None       # None: not known. `has_session` is False too when tmux gave no answer


def scan_panes(session_ids: list[str]) -> dict[str, PaneState]:
    """`has_tmux_session` and `claude_in_pane` of many tabs from one look: one tmux call and one read of the process
    table, however many tabs there are. When that call does not answer, each tab is asked by itself. Blocks, so
    callers on the event loop run it in a thread."""
    from backend.terminal.runner import USE_TMUX_WRAP, _run_tmux, _tmux_session_name
    if not USE_TMUX_WRAP:
        return {sid: PaneState(has_session=False, runs_claude=False) for sid in session_ids}
    listed = _run_tmux("list-panes", "-a", "-F", "#{session_name}\t#{pane_pid}", text=True)
    if listed is None or listed.returncode != 0:
        return {sid: _look_at_one_pane(sid) for sid in session_ids}
    panes: dict[str, list[int]] = {}
    for line in listed.stdout.splitlines():
        name, _, pid = line.partition("\t")
        if pid.strip().isdigit():
            panes.setdefault(name, []).append(int(pid))
    children = _children_by_parent() if panes else {}

    def children_of(process: psutil.Process) -> list[psutil.Process]:
        return children.get(process.pid, [])

    states = {}
    for sid in session_ids:
        pids = panes.get(_tmux_session_name(sid), [])
        runs = _as_look(*_read_claude(pids, children_of)).runs
        states[sid] = PaneState(has_session=bool(pids), runs_claude=runs)
    return states


def _look_at_one_pane(session_id: str) -> PaneState:
    from backend.terminal.runner import has_tmux_session  # noqa: PLC0415
    runs = claude_in_pane(session_id)
    has_session = True if runs else has_tmux_session(session_id)
    if has_session is None:
        return PaneState(has_session=False, runs_claude=None)
    return PaneState(has_session=has_session, runs_claude=runs)


def _children_by_parent() -> dict[int, list[psutil.Process]]:
    children: dict[int, list[psutil.Process]] = {}
    for pid in psutil.pids():
        try:
            process = psutil.Process(pid)
            children.setdefault(process.ppid(), []).append(process)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            # benign: a process that ended, or that cannot be read, is no tab's claude
            continue
    return children


def find_claude_descendant(root_pid: int, max_depth: int = 6) -> int | None:
    """旧 API 互換 wrapper (= autoresume_watchdog が pid だけ欲しい時に使う)。

    内部は _find_claude_descendant_info を呼んで pid だけ返す。 backend-F-24 で内部実装は
    psutil 1 ループ化済 (= 旧 pgrep + ps 連打は廃止)。
    """
    info = _find_claude_descendant_info(root_pid, max_depth=max_depth)
    return info[0] if info is not None else None


def process_start_time(pid: int) -> float | None:
    """互換 API: psutil 経由で create_time を返す。 旧 ps lstart より精度高い (= unix
    epoch float そのまま)。"""
    try:
        return float(psutil.Process(pid).create_time())
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None


def process_cwd(pid: int) -> str | None:
    """互換 API: psutil 経由で cwd を返す (= macOS は内部で lsof 相当を呼ぶ)。 旧 lsof
    fork 経路より軽い。"""
    try:
        return psutil.Process(pid).cwd() or None
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return None
