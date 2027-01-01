"""The words of the two notices of the watch for a stall (`rules/slip_watch.py`). They name rows by number and pull requests by repository and number,
never a title. Pure. Used by `doors/slip_watch_door.py`.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from backend.deck.rules.finish_time import MS_PER_HOUR, PACE
from backend.deck.rules.slip_watch import Pull, Slip


def _clock(at_ms: float) -> str:
    """The time on this machine's clock, to the minute."""
    return datetime.fromtimestamp(at_ms / 1000).astimezone().strftime("%m-%d %H:%M")


def slip_words(slip: Slip) -> str:
    hours = int((slip.to_ms - slip.from_ms) // MS_PER_HOUR)
    head = (f"「実行中」の終わりの見込みが {hours} 時間先へ延びました: {_clock(slip.from_ms)} → {_clock(slip.to_ms)} "
            "(前の見回りの後に実行中へ足した行の分は数えていません)。")
    if slip.leading == PACE:
        return (f"{head}\n理由は速さです (直近 3 時間で済んだ行の速さだと、 開いている行が終わるまでがいちばん長い)。 "
                "どの行が開いているかは `tabs deck list --state open` で読めます")
    book, _, number = slip.leading.rpartition(":")
    return (f"{head}\n理由の行は #{number} (帳面 {book}) です (いちばん長い並びで、 いま動いていない一番手前の行)。 "
            f"`tabs deck show {number} --book {book}` で読んでください")


def pulls_words(pulls: Sequence[Pull], now: datetime) -> str:
    lines = [f"- {pull.repo} #{pull.number} (緑になって {(now - pull.green_since) // timedelta(hours=1)} 時間) {pull.url}" for pull in pulls]
    return "\n".join([f"検査が全部緑のまま 1 時間以上入っていない PR が {len(pulls)} 本あります:", *lines,
                      "中身を確かめて、 入れるか、 入れない理由を片付けてください"])
