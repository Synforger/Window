"""How a tab sees the other tabs in `tabs list`: which tabs work in a boundary the viewer does not know, and what is
shown of them instead (the tier cell `HIDDEN` and the name cell `hidden_name`). The guard answers
(`guard_questions.py`); nothing here asks the backend.

The viewer is a claude session: the one of the tab that asks, or `NOBODY`, a reader that has read no boundary (the
reader of what every tab reads, such as the load watch's state file).

`Sight` is the judgement of one viewer over one look (one listing, one round of the load watch, one `tabs capacity`).
It asks the guard once per tab it is asked about, several at once (`Sight.prefetch`), and about all the folders of the
look in one question (`Sight.prefetch_folders`). Nothing is remembered beyond the `Sight`, because the marks change
with time in the resident backend. The functions `known_to`, `works_unknown` and `is_seen` answer one question through
a new `Sight`.

Used by `tabs.py` (the listing and the outward names of `send`), `capacity.py` and the load watch
(`backend/machine_load/reader_masks.py`), so that the heavy bundles of the machine's load are hidden as the listing
hides their tabs.
"""
from __future__ import annotations

import json
import os
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from backend.cli.guard_questions import covers, shown_folders

_PLATFORM_ROOT = os.environ.get("AGENT_PLATFORM_ROOT")
#: 番人の印の置き場。 根が無い時は今までの既定
MARKS = Path(os.environ.get("AREA_GUARD_STATE") or (
    Path(_PLATFORM_ROOT).expanduser() / "state/guard/marks" if _PLATFORM_ROOT else Path.home() / ".cache/area-guard"))


def read_areas(session: str) -> int:
    """その会話が読んだ境界の数 (= 番人が持つ印。 名前は出さない)。"""
    try:
        data = json.loads((MARKS / f"{session}.json").read_text())
    except (OSError, ValueError):
        return 0
    return len(data if isinstance(data, list) else data.get("areas") or [])


#: このタブが知らない境界のタブに、 階層と名前の代わりに出す語 (= 階層と名前は、 そのタブが働く場所を言う)。
HIDDEN = "別の境界"
#: The session of a reader that has read no boundary: it knows a tab only when the tab has read none and works in none
NOBODY = ""
#: このエージェントの物ではないタブの階層の欄に出す語
OTHER_AGENT = "別の agent"


class Place(NamedTuple):
    """タブが働く場所。 階層は別の agent のタブなら `OTHER_AGENT`、 階層の分からないこのエージェントのタブなら `None`。"""
    tier: str | None
    folder: Path | None
    conversation: str | None
    marks: int


#: How many questions to the guard run at the same time in `Sight.prefetch` (= a busy machine is not eaten by a
#: listing that asks about every tab)
GUARD_ASKS_MAX = 4


class Sight:
    """What the viewer (claude session `mine`) sees of the other tabs, for one look. The guard is asked once per
    conversation and once per folder; ask it for many conversations at once with `prefetch`, and for all the folders in
    one question with `prefetch_folders`. A new `Sight` forgets everything, so make one per look and drop it."""

    def __init__(self, mine: str | None) -> None:
        self.mine = mine
        self._known: dict[str, bool] = {}
        self._is_shown: dict[str, bool] = {}

    def known(self, conversation: str) -> bool:
        """Whether the viewer knows every boundary `conversation` has read (the guard answers; the same conversation
        is asked once). Not known when the viewer's conversation is unknown or the guard cannot answer."""
        if conversation not in self._known:
            self._known[conversation] = self._ask_guard(conversation)
        return self._known[conversation]

    def prefetch(self, conversations: Iterable[str]) -> None:
        """Ask the guard about the `conversations` not asked yet, several at once, so that `known` calls it no more."""
        pending = list(dict.fromkeys(conversation for conversation in conversations if conversation not in self._known))
        if not pending:
            return
        with ThreadPoolExecutor(max_workers=min(GUARD_ASKS_MAX, len(pending))) as pool:
            self._known.update(zip(pending, pool.map(self._ask_guard, pending)))

    def prefetch_folders(self, folders: Iterable[Path | str | None]) -> None:
        """Ask the guard about those of `folders` not asked yet, in one question, so that `works_unknown` calls it no
        more. A viewer whose conversation is unknown asks nothing."""
        if self.mine is None:
            return
        homes = dict.fromkeys(os.path.realpath(folder) for folder in folders if folder is not None)
        pending = [home for home in homes if home not in self._is_shown]
        if pending:
            shown = shown_folders(self.mine, pending)
            self._is_shown.update((home, home in shown) for home in pending)

    def asks_guard(self, place: Place, *, is_self: bool) -> bool:
        """Whether `is_seen` asks the guard what the tab of `place` has read (= `prefetch` its `conversation` first). A tab
        whose folder lies in a boundary the viewer does not know is hidden whatever the guard says, so it is not asked."""
        return (place.tier is not None and not is_self and bool(place.marks)
                and not self.works_unknown(place.folder))

    def works_unknown(self, folder: Path | None) -> bool:
        """Whether `folder` (the tier folder of another tab, or a working folder) lies in a boundary the viewer does
        not know (the guard answers; the same folder is asked once). A tab that has just started has read no boundary
        yet, so the marks alone cannot hide it; its working folder is fixed from the start. Unknown when the viewer's
        conversation is unknown or the guard cannot answer."""
        if folder is None:
            return False
        if self.mine is None:
            return True
        self.prefetch_folders([folder])
        return not self._is_shown[os.path.realpath(folder)]

    def visible(self, place: Place) -> bool:
        """Whether the viewer may be shown the tier and name of the tab at `place`: judged by the boundaries the tab
        has read and by the boundary its tier folder lies in (the folder first, which needs no question to the guard)."""
        return not self.works_unknown(place.folder) and (not place.marks or self.known(place.conversation))

    def is_seen(self, place: Place, *, is_self: bool) -> bool:
        """Whether the viewer sees the tab of `place` with its own tier and name, as `tabs list` shows it: its own
        tab (`is_self`) always, any other one when its tier is known and it is `visible`."""
        return place.tier is not None and (is_self or self.visible(place))

    def _ask_guard(self, conversation: str) -> bool:
        """The guard's `--covers` for `conversation`: no when the viewer has no session."""
        return bool(self.mine) and covers(self.mine, conversation)


def known_to(me: str | None, other: str) -> bool:
    """`Sight.known` for the viewer (claude session `me`), answered once."""
    return Sight(me).known(other)


def works_unknown(me: str | None, folder: Path | None) -> bool:
    """`Sight.works_unknown` for the viewer (claude session `me`), answered once."""
    return Sight(me).works_unknown(folder)


def is_seen(place: Place, *, is_self: bool, mine: str | None) -> bool:
    """`Sight.is_seen` for the viewer (claude session `mine`), answered once."""
    return Sight(mine).is_seen(place, is_self=is_self)


def hidden_name(outward: dict[str, str], folder: Path | None) -> str:
    """伏せたタブの名前の欄。 その階層の folder が見せてよい外向きの名前の folder と同じならその名前、 でなければ
    伏せたまま (= 伏せた行だということは、 階層の欄の `別の境界` が言う)。"""
    name = next((name for name, where in outward.items() if folder is not None and where == os.path.realpath(folder)), None)
    return name or f"({HIDDEN}のタブ)"
