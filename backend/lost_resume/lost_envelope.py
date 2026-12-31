"""The message the client types into a tab that lost its claude in the middle of its work (`lost-resume`), and the words
of the push that tells the operator the client could not. The first line of the message is the one the client's own
notices begin with, so a reader can tell the operator did not type it; what a task ran comes from the conversation, so it
is made harmless before it goes inside. A child's parent is told by `child_watch/watch_envelope.py` instead.
"""
from __future__ import annotations

from backend._common.lost_mark import LostMark
from backend.jsonl.jsonl_predicates import CLIENT_NOTICE_OPENING as OPENING
from backend.jsonl.jsonl_predicates import LOST_RESUME_TAG as TAG
from backend.jsonl.jsonl_predicates import client_envelope, plain_text
from backend.lost_resume.lost_judgement import GIVE_UP_SEC
from backend.sleep.background_tasks import AGENT, BASH, MONITOR

_KINDS = {BASH: "Bash", MONITOR: "Monitor", AGENT: "sub-agent"}
# Read by the tab and by the operator, who reads Japanese.
_HEAD = "この会話は、仕事の途中で Claude が居なくなって切れました。"
_TO_DO = ("することは次の通りです。\n"
          "- 書きかけを確かめ、結果の記録が無い物だけを流し直す\n"
          "- 操作者に訊いていた事は答えが出ていないので、訊き直す\n"
          "- 会話の外で流した命令 (nohup や切り離した script) も消えていることがあるので、自分のメモや記録が名指す物が生きているかを確かめる\n"
          "もう引き継いだ仕事か、要らない仕事なら、そう 1 行で返して終えてください。")


def lost_resume_envelope(mark: LostMark) -> str:
    """The message that tells the tab of the stop `mark`: that it was cut off, what was lost with it and what to do."""
    parts = [_HEAD]
    if mark.tasks:
        lines = [f"- {task.id} ({_KINDS.get(task.kind, task.kind)}) {task.what}".rstrip() for task in mark.tasks]
        parts.append("\n".join(["消えた裏の命令:", *lines]))
    if mark.bookings:
        parts.append("\n".join(["消えた予約:", *(f"- {booking}" for booking in mark.bookings)]))
    parts.append(_TO_DO)
    return client_envelope(OPENING, TAG, plain_text("\n".join(parts)), {"stop": mark.stop})


def gave_up_words(mark: LostMark) -> str:
    """The body of the push that tells the operator the client could not carry the tab on: one short line."""
    if mark.sent_count:
        return f"途中で切れて、{mark.sent_count} 回起こしても続きませんでした"
    return f"途中で切れて、{GIVE_UP_SEC // 3600} 時間たっても起こせませんでした"


def not_started_words(tries: int) -> str:
    """The body of the push that tells the operator a tab's new conversation could not be started: one short line. No try
    counts when the pane could never be read."""
    if tries:
        return f"新しい会話を {tries} 回始めようとして、始められませんでした"
    return f"{GIVE_UP_SEC // 3600} 時間たっても、新しい会話を始められませんでした"
