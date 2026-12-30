"""`tabs deck notice`: putting a notice out to the tabs, and the list of the notes that are still told.

    tabs deck notice add --title <text> --what <text> --do <text> [--when now|next_start] [--to <tier>[,<tier>]] [--until <day>]
                                                                 put a notice out (only a tab of a tier the machine's configuration lists; `notice_not_yours` otherwise).
                                                                 Told at the next start of each tab unless `--when now`, to every tier unless `--to` (a tier and
                                                                 those below it), for 14 days unless `--until`
    tabs deck notice list                                        the notes that are not past their last day, each with how many tabs got it

The words are made into calls here (`deck_plan.plan_of` takes them from `_HANDLERS`) and the answers into lines (`cli/deck.py`). Used by `cli/deck_plan.py` and `cli/deck.py`.
"""
from __future__ import annotations

import urllib.parse
from typing import Any

from backend.cli.deck_plan import BadWords, Plan, _given, _options

ADD_WORD = "add"
LIST_WORD = "list"
USAGE = ("使い方: tabs deck notice add --title <題> --what <何が変わったか> --do <受けたタブがする事> [--when now|next_start] [--to <段>[,<段>]] "
         "[--until <YYYY-MM-DD>] / tabs deck notice list")


def notice_plan(rest: list[str], tab: str) -> Plan:
    """`tabs deck notice add ...` or `tabs deck notice list`."""
    if rest == [LIST_WORD]:
        return Plan("GET", f"/deck/notices?{urllib.parse.urlencode({'tab': tab})}")
    if rest[:1] != [ADD_WORD]:
        raise BadWords(USAGE)
    plain, given, _ = _options(rest[1:], {"--title", "--what", "--do", "--when", "--to", "--until"})
    if plain or not {"--title", "--what", "--do"} <= given.keys():
        raise BadWords(USAGE)
    body: dict[str, Any] = {"tab": tab, **_given(given, title="--title", what="--what", do="--do", when="--when", until="--until")}
    if "--to" in given:
        body["to"] = [name.strip() for name in given["--to"].split(",")]
    return Plan("POST", "/deck/notices", body)


def notices_text(body: dict[str, Any]) -> str:
    """The list: two lines for each note, its title and then when, to whom, until when and who got it."""
    lines = [f"[{note['id']}] {note['title']}\n  {_reach(note)}" for note in body.get("notices") or []]
    return "\n".join(lines) if lines else "期限の内の知らせはありません"


def added_text(body: dict[str, Any]) -> str:
    """What `notice add` printed: the note that was put out, and who got it at once."""
    note = body["notice"]
    said = f"知らせを出しました [{note['id']}]\n  {_reach(note)}"
    if note["when"] == "next_start":
        said += "\n  起きているタブには送っていません。 各タブが次の `tabs deck mine` で 1 回読みます"
    return said


def _reach(note: dict[str, Any]) -> str:
    peers = [*(f"{name} へ渡した" for name in note["told_peers"]), *(f"{name} へはまだ" for name in note["waiting_peers"])]
    return "  ".join([f"いつ: {note['when']}", f"誰に: {', '.join(note['to']) or '全部の段'}", f"いつまで: {note['until'] or '期限なし'}",
                      f"届いた: この機械のタブ {note['told_tabs']}", *peers])
