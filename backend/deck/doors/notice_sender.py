"""Telling the tab that holds a row after a write that named it: a wait that ended (the tier that holds the row), a question of
the operator's that was answered (the tab that holds the question; its tier when that tab is closed, `notice_heir.py`), a row given to a tier (the tab of that tier), or the operator's run of rows (start, tell again, stop, held back by a row that nobody moves; a tier with no tab gets one placed to be told to start
or that a row it holds is in such a hold; an entry of work another tier wrote on a row, `logged_door.py`). The notice is kept in the book first
(`pending_notices`, the mark of what is owed), then sent as one message with `deliver_or_keep` (which wakes a sleeping tab, and keeps the line
behind the ones already kept for it), and marked delivered when that took it. A tab the account hold keeps asleep is sent nothing: its notices stay owed, not
counted, so that they are dropped or joined here once it may run. What is made after the sends of a pass (the day's digests) is told which notices wait for such a tab. A notice that could not be sent stays owed: the
patrol of `loops.py` sends it again, at the start of the backend and every few minutes, for a week (what waits for a held tab is not given up): a refused one waits longer after each refusal, and those
that only tell one tab of this machine something go as one message (`rules/resend_rules.py`). A notice whose row moved on before it could be sent is
given up unsent (`rules/notice_rules.py`). A notice of a book with a boundary is never carried to the other machine: with no tab or tier of
it on this one it is finished at once, and its row says so. The message carries
the book and the row's id only, no title or answer: the tab reads those with `tabs deck show`, which judges what it may
read (a notice that the operator saw or put back a change, or did a thing, names the card or the thing in its detail). A
notice of an ended wait also says, to a reader of the book alone (`closed_words_door.py`), the head of the proof or reason
each row it waited for was closed with, read as it is sent. A notice of a stall that is about no row (`rules/notices.py` `is_about_no_row`) names
none, and nothing of it is written on the row it is kept on. Used by `routes/deck.py`, `routes/deck_operator.py`, `doors/slip_watch_door.py` and
`loops.py`.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from functools import reduce
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Sequence

from fastapi import HTTPException

from backend._common import config as _config
from backend._common.main_tab import main_tab_of
from backend._common.state import sessions_meta
from backend._internal.stop_signal import BackendStopping
from backend.deck.doors import closed_words_door, deck_wake, logged_door
from backend.deck.doors.notice_relay import notice_route
from backend.deck.doors.notice_relay.notice_carry import Carried, carry
from backend.deck.doors.notice_relay.notice_route import NoticeRoute
from backend.deck.doors.open_books import database_of
from backend.deck.event import Event
from backend.deck.doors.tier_id import make_tier_id, party_in_log, split_tier_id
from backend.deck.notice import NOTE_BREAK, Notice
from backend.deck.pending_notice import PendingNotice
from backend.deck.rules import closed_words, resend_rules, run_reason, run_state
from backend.deck.rules.closed_words import ClosedWords
from backend.deck.rules.dates import parse_time
from backend.deck.rules.notice_rules import RESULT_KINDS, rows_of, stale_reason
from backend.deck.rules.notices import freed_together, is_about_no_row, is_release, logged_of, release_of, slipping_words, together_of
from backend.deck.service import pending_notice_service, read_service, row_origin_service, run_service
from backend.deck.store.book_declarations import read_declarations
from backend.deck.store.deck_database import DeckDatabase
from backend.deck.vocabulary import NoticeKind
from backend.jsonl.jsonl_predicates import CLIENT_NOTICE_OPENING, client_envelope
from backend.routes.agent_messages import UNCONFIRMED_CODE, deliver_or_keep
from backend.terminal.tab_tier import tab_tier
from backend.tier_tabs.tier_tabs import folder_tiers, tier_agents

logger = logging.getLogger(__name__)

TAG = "deck-notice"
SENTENCES = {
    NoticeKind.UNBLOCKED: ("Deck の行 {item} (帳面 {book}) が待っていた行は、 全部済か取りやめになりました。 進めていた仕事なら続けてよい状態です "
                           "(まだ始めていない行なら、 始める合図ではありません)"),
    NoticeKind.ANSWERED: "Deck の行 {item} (帳面 {book}) に操作者の答えが入りました",
    NoticeKind.ASSIGNED: "Deck の行 {item} (帳面 {book}) があなたの段の担当になりました",
    NoticeKind.DECIDED: "あなたが出した提案 {detail} (帳面 {book}) を操作者が決めました",
    NoticeKind.WITHDRAWN: "あなたが出した提案 {detail} (帳面 {book}) を操作者が取り下げました",
    NoticeKind.OFF_RULE: "",
    NoticeKind.DIGEST: "",
    NoticeKind.SEEN: "操作者があなたの変更『{detail}』(帳面 {book}) を見ました",
    NoticeKind.REVERTED: "操作者があなたの変更『{detail}』(帳面 {book}) を元へ戻しました",
    NoticeKind.CHECKED: "Deck の行 {item} (帳面 {book}) は、 確かめが当たったので機械が済にしました。 証拠: {detail}",
    NoticeKind.DID: "操作者が『{detail}』をやったと押しました",
    NoticeKind.NEXT_CHECK: ("あなたの段が持つ Deck の行 {item} (帳面 {book}) は待ちのままで、 次に当てる日 {detail} を過ぎました。 待っている相手に当て直し、 `tabs deck set <番号> --next-check <次の日>` で日を直すか、 "
                            "待ちが済んだなら `tabs deck todo <番号>` か `done` で動かしてください"),
    NoticeKind.DUE_FOLLOW: ("あなたの段が持つ Deck の行 {item} (帳面 {book}) の期日は、 合わせた先が動きました: {detail}。 期日を合わせ直すか (`tabs deck set <番号> --due <日>`)、 "
                            "合わせた先を直してください (`--due-follows`)"),
    NoticeKind.RUN_START: "",
    NoticeKind.RUN_NUDGE: "",
    NoticeKind.RUN_STOP: "",
    NoticeKind.RUN_BLOCKED: "",
    NoticeKind.RECHECK: ("あなたが操作者に出したタスク {item} (帳面 {book}) は、 期日 {detail} の翌日になっても開いたままです。 まだ要りますか。 "
                         "要らなければ閉じ (済か取りやめ)、 要るなら期日を直してください。 直るまで操作者の画面の札には「作った側が当て直し中」と出ます"),
    NoticeKind.LOGGED: "",
    NoticeKind.SLIPPING: "",
}

# What the words of a press hold for money, things that cannot be undone and things that reach people: pressing run is not a yes to them.
RUN_LIMITS = "人や外へ届く物・金・戻せない物は、 今までどおり問いで止まってください"
# What the rows of the run are, whichever way they came in: the receiving tab's rules read the words of the press in it.
RUN_ROWS = "操作者が画面で実行を押した行か、 会話の頼みで実行中に入った行"
# The rows of the run by the way each came in (`rules/run_reason.py`), so that the receiving tab reads them apart. The operator's words are never put
# in a notice, which crosses places and machines: the tab reads them with `tabs deck show`.
RUN_ROWS_BY_FORM = {
    run_reason.SCREEN: "操作者が画面で実行を押した行",
    run_reason.TALK: "会話の頼みで実行中に入った行",
    run_reason.GIVEN: "操作者が画面で渡し、 タブが実行中に入れた行",
    run_reason.NEEDED: "実行中の行に先に要るので入った行",
    run_reason.ANSWERED: "待っていた先の行に操作者の答えが入り、 実行中に入った行",
    run_reason.AFTER_DONE: "手前の行が済んで実行中に入った行",
    run_reason.AFTER_CANCEL: "手前の行が取りやめになって実行中に入った行",
    run_reason.UNKNOWN: RUN_ROWS,
}
# What a row of the run takes to be put to wait: a tab cannot do it on its own (`rules/state_moves.py` `run_wait_problems`).
WAIT_ON_WORDS = ("実行中の行は、 操作者の言葉を添えた時 (`--operator-quote \"<原文>\"`) だけ通ります。 "
                 "言葉がこの会話の記録に無ければ `tabs deck ask` で問い直してください")
# What stands before the start of a row whose wait ended on a row the operator answered: the answer may say not to go on.
READ_ANSWER = ("先に `tabs deck show {answered} --book {book}` で答えを読み、 進めない答えなら始めずに、 待ちか取りやめにして理由を書いてください "
               "(" + WAIT_ON_WORDS + ")")
# The same for a start that names the rows alone, whose answer is found through how each went in.
ANSWERED_HINT = (" (先に始まったきっかけの行を `tabs deck show <番号> --book {book}` で読み、 進めない答えなら始めずに、 待ちか取りやめにして理由を書いてください。 "
                 + WAIT_ON_WORDS + ")")
# What a row of the run that cannot go on is left to do.
IN_RUN_NO_WAIT = ("実行中の行は待ちに出来ません。 残りが在るなら続け、 待つだけの分は実行中でない別の行に分けてこの行を済にするか、 "
                  "`tabs deck ask` で操作者に問うてください")
# What a wait Deck took off a row outside the run may be followed by.
WAIT_AGAIN = "まだ待つ相手が居るなら、 待ちに戻してください"
# What an `unblocked` says of a wait Deck took off its row.
RELEASED_SENTENCE = ("Deck の行 {item} (帳面 {book}) が待っていた行は、 全部済か取りやめになりました。 Deck が待ちを外して未着手へ戻しました。 "
                     "消した待ちの文は `tabs deck record {item} --book {book}` で読めます。 {then}")
# The same, said once for several rows.
RELEASED_TOGETHER = "Deck が待ちを外した行の、 消した待ちの文は `tabs deck record <番号> --book {book}` で読めます。 {then}"
# Where the tab reads the words of a request.
TALK_WORDS_HINT = " (頼みの言葉は `tabs deck show <番号> --book {book}` の「始まったきっかけ」で読めます)"
# What an `unblocked` or `answered` notice of a run row says on top of its own sentence.
RUN_SENTENCE = "実行中の行です。 始めてください ({rows}です。 " + RUN_LIMITS + ")"
RUN_UNBLOCKED_SENTENCE = "Deck の行 {item} (帳面 {book}) が待っていた行は、 全部済か取りやめになりました"

# Makes what is due once the sends of a pass are over, and answers the lines it kept as `(book, database, notice)`. It is given the owed notices that wait for a
# held tab, as `(database path, notice id)`, and who was owed a digest when the pass began, as `(database path, recipient)`.
MakeNotices = Callable[[set[tuple[str, int]], set[tuple[str, str]]], Awaitable[list[tuple[str, DeckDatabase, PendingNotice]]]]

_tasks: set[asyncio.Task] = set()
_in_flight: set[tuple[str, int]] = set()


# What the notice of a decision says when the operator wrote a sentence with it: the proposal (or, for the changes a tab wrote on its own, the day and how many), then the sentence.
NOTED_SENTENCES = {
    NoticeKind.DECIDED: "操作者が提案『{detail}』を通した: {note}",
    NoticeKind.WITHDRAWN: "操作者が提案『{detail}』を取り下げた: {note}",
    NoticeKind.SEEN: "操作者が変更『{detail}』を見た: {note}",
    NoticeKind.REVERTED: "操作者が変更『{detail}』を戻した: {note}",
    NoticeKind.DID: "操作者が『{detail}』をやったと押しました: {note}",
    NoticeKind.REFUSED: "操作者が提案『{detail}』を通そうとして、 断られました。 画面に出た文:\n{note}\n直して出し直してください",
}
# What stands in the detail of a `did` before the numbers of the rows the same press freed for the same tab, and what is then said of them.
FREED_BREAK = "\x1f"
FREED_SENTENCE = "。 これを待っていた行 {rows} は、 進めていた仕事なら続けてよい状態です (まだ始めていない行なら、 始める合図ではありません)"


def _block(notice: Notice, book: str, words: str) -> str:
    """The message of a notice: the client's opening line, then a block that names the kind, the book and the row (none for a notice about no row) and
    holds `words`."""
    row = {} if is_about_no_row(notice) else {"item": notice.item_id}
    return client_envelope(CLIENT_NOTICE_OPENING, TAG, words, {"kind": notice.kind.value, "book": book, **row})


def _off_rule_text(notice: Notice, book: str) -> str:
    """The message of rows that no longer fit the rules: the lines (`#<row> : <codes>`) and how each kind of code is mended."""
    return _block(notice, book, (
            f"Deck の決まりに合わなくなった行があります (帳面 {book})。 行と、 断られる理由のコードです:\n{notice.detail}\n"
            f"直し方: `tabs deck show <番号> --book {book}` で読み、 `missing_field:<欄>` は `tabs deck set <番号> --<欄> <値>` で欄を埋めてください。 "
            "`missing_field:depends` は、 先に要る行があれば `--depends <番号>`、 無ければ `--no-depends` です (同じ `set` で見積もりの 3 つも書いてください)。 "
            "`parent_must_be:*` と `parent_closed:*` は付け先の親が合いません: 本物の親を決め直すか、 その項目を取り下げて出し直してください。 "
            "`due_beyond_work` は、 期日が残りの作業と先に要る行の終わりから出る日より先です: `tabs deck mine` に出る置ける日まで `--due` を手前へ直すか、 何を待つかを行に書いてください "
            "(先に要る行は `--depends <番号>`、 決まった予定は `--due-follows event:<id>`、 今やらないなら `tabs deck someday <番号>`)。 "
            "行の後ろが (問い) の行は、 操作者を待っている問いが今の形でない物です。 `missing_field:since_last|now_state|outcomes|conclusion` は欄が無く、 "
            "`unreadable_words:<欄>:<語>` は行の番号・commit の hash・棚卸しの番号・票の名前が入っています。 番号を使わない普通の文で、 `tabs deck ask <問い> --under <番号> --rewrite "
            "--since-last <その後の流れ> --now <今どうなっているか> --outcome \"<候補>: <選ぶと起きる事>\" (候補の数だけ) --recommendation <推奨> --conclusion <理由> --candidates <a,b> --due <日>` で書き直します。 "
            "直るまで、 `tabs deck mine` の末尾に「決まりに合わない行」と出ます"))


def _digest_text(notice: Notice, book: str) -> str:
    """The message of a digest of what stands still: its words are made when it is kept (`rules/stall_digest_text.py`)."""
    return _block(notice, book, f"{notice.detail}\n中身は `tabs deck show <番号> --book {book}` で読めます")


def _numbers(item_ids: Sequence[int]) -> str:
    return "、 ".join(f"#{item_id}" for item_id in item_ids)


def _rows_by_form(numbers: Sequence[int], book: str, forms: Mapping[int, str]) -> list[str]:
    """A line for each way the rows `numbers` came into the run, in the order of `RUN_ROWS_BY_FORM`."""
    lines = []
    for form, words in RUN_ROWS_BY_FORM.items():
        if found := [number for number in numbers if forms.get(number, run_reason.UNKNOWN) == form]:
            hints = {run_reason.TALK: TALK_WORDS_HINT, run_reason.ANSWERED: ANSWERED_HINT}
            hint = hints.get(form, "").format(book=book)
            lines.append(f"{words}です (帳面 {book}): {_numbers(found)}{hint}")
    return lines


def _run_text(notice: Notice, book: str, forms: Mapping[int, str]) -> str:
    """The message of a press, of telling again and of a stop: the rows by number, and how to go about them."""
    if notice.kind is NoticeKind.RUN_STOP:
        working, queued = run_state.stop_numbers(notice.detail)
        lines = [f"操作者が画面で実行を止めました (帳面 {book})"]
        if working:
            lines.append(f"{_numbers(working)} は区切りまで進めて、 今の状態を行に書いて止まってください (`tabs deck log <番号> --what <今の状態> --next <次の 1 手> --book {book}`)")
        if queued:
            lines.append(f"{_numbers(queued)} は始めないでください")
    else:
        numbers = run_state.numbers_of(notice.detail)
        head = [] if notice.kind is NoticeKind.RUN_START else ["知らせ直しです。 次の行が動いていません"]
        lines = [*head, *_rows_by_form(numbers, book, forms), f"着手してください (`tabs deck start <番号> --book {book}`)"]
        if len(numbers) > 1:
            lines.append("2 本以上なので、 子のタブに 1 本ずつ渡して同時に進めてください")
        if notice.kind is NoticeKind.RUN_NUDGE:
            lines += ["手が別の行で塞がっているなら、 子のタブに渡してください (`tabs new --row <番号>`)", IN_RUN_NO_WAIT]
        lines.append(f"名指した行についての操作者の頼みとして扱います。 {RUN_LIMITS}")
    body = "。 ".join(lines)
    return _block(notice, book, f"{body}。 中身は `tabs deck show <番号> --book {book}` で読めます")


def _logged_text(notice: Notice, book: str) -> str:
    """The message of a guest's entry of work: the row, who wrote it, the head of what happened, and that it neither asks for work nor starts any."""
    writer, words = logged_of(notice)
    head = f"Deck の行 {notice.item_id} (帳面 {book}) に、 行を持たない段 {writer} が作業の記録を 1 件書きました"
    said = f"{head}:\n> {words}\n" if words else f"{head}。 "
    return _block(notice, book, f"{said}知らせだけで、 仕事の頼みでも着手の合図でもありません。 中身は `tabs deck record {notice.item_id} --book {book}` で読めます")


def _followed(text: str, more: str) -> str:
    """`more` said after `text`: straight away after lines that end in a line break, else as the next sentence."""
    return f"{text}{more}" if text.endswith("\n") else f"{text}。 {more}"


def _with_closed(sentence: str, closed: Sequence[ClosedWords], book: str) -> str:
    """`sentence` followed by what the rows it waited for were closed with."""
    return f"{sentence}。\n{closed_words.section(closed, book)}" if closed else sentence


def _together_text(notice: Notice, book: str, forms: Mapping[int, str], closed: Sequence[ClosedWords]) -> str:
    """The message of the rows of one tier that one close freed: the ones to start, by the way each came into the run, then the ones only told."""
    together = together_of(notice)
    assert together is not None
    started, back, released, answered = together
    lines = [_with_closed(f"Deck の行が待っていた行は、 全部済か取りやめになりました (帳面 {book})", closed, book)]
    if started:
        lines += [*filter(None, (closed_words.read_first(closed),)), f"実行中の行です。 始めてください: {_numbers(started)}", *_rows_by_form(started, book, forms),
                  *(READ_ANSWER.format(answered=number, book=book) for number in answered),
                  f"着手してください (`tabs deck start <番号> --book {book}`)"]
        if len(started) > 1:
            lines.append("2 本以上なので、 子のタブに 1 本ずつ渡して同時に進めてください")
        lines.append(RUN_LIMITS)
    if back:
        lines.append(f"次の行は、 進めていた仕事なら続けてよい状態です (まだ始めていない行なら、 始める合図ではありません): {_numbers(back)}")
    if released:
        then = " ".join(filter(None, (WAIT_AGAIN if back else "", IN_RUN_NO_WAIT if started else "")))
        lines.append(RELEASED_TOGETHER.format(book=book, then=then))
    return _block(notice, book, _followed(reduce(_followed, lines), f"中身は `tabs deck show <番号> --book {book}` で読めます"))


def _blocked_text(notice: Notice, book: str) -> str:
    """The message of rows of the run held back by a row that nobody moves: the rows by number alone."""
    blocker, held = f"#{notice.item_id}", _numbers(run_state.blocked_numbers(notice.detail))
    return _block(notice, book, (
            f"Deck の行 {blocker} (帳面 {book}) が止まっていて、 それを先に要る次の行が進めません: {held}。 "
            f"{blocker} を持っているなら: 残りが見るだけ・待つだけなら、 その分を別の行に分けて、 この行を済にしてください。 "
            f"止められた行を持っているなら: 先の行が無くても始められるなら、 線を外して着手してください (`tabs deck unlink <線の番号> --book {book}`。 "
            f"線の番号は `tabs deck show <番号> --book {book}` で読めます)。 "
            f"どちらも無理なら、 `tabs deck ask` で操作者に問うてください。 {IN_RUN_NO_WAIT}。 "
            f"中身は `tabs deck show <番号> --book {book}` で読めます"))


def notice_text(notice: Notice, book: str, forms: Mapping[int, str] | None = None, closed: Sequence[ClosedWords] = ()) -> str:
    """The message a notice is sent as: the client's opening line, then a block that names the kind, the book and the row. A decision of a proposal
    that carries the operator's sentence (after `NOTE_BREAK` in the detail) says the proposal and the sentence. `forms` says how each row of the run
    it names came in (`run_forms`); `closed` what the rows an ended wait waited for were closed with, for a reader who may be told."""
    forms = forms or {}
    if notice.kind is NoticeKind.OFF_RULE:
        return _off_rule_text(notice, book)
    if notice.kind is NoticeKind.DIGEST:
        return _digest_text(notice, book)
    if notice.kind is NoticeKind.LOGGED:
        return _logged_text(notice, book)
    if notice.kind is NoticeKind.SLIPPING:
        return _block(notice, book, slipping_words(notice))
    if together_of(notice) is not None:
        return _together_text(notice, book, forms, closed)
    if notice.kind in (NoticeKind.RUN_START, NoticeKind.RUN_NUDGE, NoticeKind.RUN_STOP):
        return _run_text(notice, book, forms)
    if notice.kind is NoticeKind.RUN_BLOCKED:
        return _blocked_text(notice, book)
    starts = run_state.has_start_mark(notice)
    notice, released, answered = release_of(run_state.without_start_mark(notice))
    said, _, freed = notice.detail.partition(FREED_BREAK)
    detail, has_note, note = said.partition(NOTE_BREAK)
    if has_note and notice.kind in NOTED_SENTENCES:
        sentence = NOTED_SENTENCES[notice.kind].format(detail=detail, note=note)
    else:
        sentence = SENTENCES[notice.kind].format(item=notice.item_id, book=book, detail=detail)
    if freed:
        sentence += FREED_SENTENCE.format(rows=freed)
    if released:
        sentence = RELEASED_SENTENCE.format(item=notice.item_id, book=book, then=IN_RUN_NO_WAIT if starts else WAIT_AGAIN)
    elif starts and notice.kind is NoticeKind.UNBLOCKED:
        sentence = RUN_UNBLOCKED_SENTENCE.format(item=notice.item_id, book=book)
    sentence = _with_closed(sentence, closed, book)
    if answered is not None:
        sentence = _followed(sentence, READ_ANSWER.format(answered=answered, book=book))
    if starts:
        if (first := closed_words.read_first(closed)) is not None:
            sentence = _followed(sentence, first)
        sentence = _followed(sentence, RUN_SENTENCE.format(rows=RUN_ROWS_BY_FORM[forms.get(notice.item_id, run_reason.UNKNOWN)]))
    if notice.kind in (NoticeKind.DECIDED, NoticeKind.WITHDRAWN, NoticeKind.REFUSED):
        return _block(notice, book, f"{sentence}。 中身は `tabs deck proposals --book {book}` で読めます")
    return _block(notice, book, _followed(sentence, f"中身は `tabs deck show {notice.item_id} --book {book}` で読めます"))


async def run_forms(database: DeckDatabase, notice: Notice) -> dict[int, str]:
    """How each row a notice tells a holder to start came into the run, read from the record as the notice is sent; {} for any other notice."""
    if not run_state.asks_to_start(notice):
        return {}
    return await asyncio.to_thread(row_origin_service.forms_of_runs, database, rows_of(notice))


def is_remote_tab(text: str) -> bool:
    """Whether `text` names a tab of the other machine, written `<machine>:<tab id>` (how a row written through that machine records its tab)."""
    return notice_route.remote_tab_of(text, _config.AGENT_MESSAGE_PEERS) is not None


def tab_for(to: str) -> str | None:
    """The tab a notice goes to (a tier written with the other machine's name is read as this machine's tier, for when that machine has no tab of it): `to` when it is a tab's id of this machine (the main tab for a fork, also one that was closed: `_common/main_tab.py`) or a tab of the other machine (`is_remote_tab`), else the tab of the tier `to` names (a tier tab before any other;
    a child tab or a fork is not the tier's tab). None when no tab works there."""
    if (main := main_tab_of(to)) in sessions_meta:
        return main
    if is_remote_tab(to):
        return to
    if (named := notice_route.remote_tier_of(to, _config.AGENT_MESSAGE_PEERS)) is not None:
        to = named[1]
    if split_tier_id(to) is None:
        return None
    holders = [(tab_id, meta) for tab_id, meta in sessions_meta.items()
               if not meta.child and meta.parent_id is None and make_tier_id(meta.agent_id, tab_tier(tab_id)) == to]
    holders.sort(key=lambda held: (held[1].tier_tab is None, -held[1].created_at))
    return holders[0][0] if holders else None


async def route_of(database: DeckDatabase, pending: PendingNotice) -> NoticeRoute:
    """Where the owed notice goes: to the other machine for a tab of it, or for a tier whose row that machine's tab wrote last; else to this machine.
    A notice of a book with a boundary always goes to this machine."""
    machines = _config.AGENT_MESSAGE_PEERS
    to = pending.notice.to
    if not machines or database.is_company or to in sessions_meta:
        return NoticeRoute()
    # a guest's entry goes to where the holding tier is, as a word of the run does: the row's last writer may well not be of that tier
    of_the_tier = run_state.asks_to_start(pending.notice) or pending.notice.kind in (NoticeKind.RUN_STOP, NoticeKind.RUN_BLOCKED, NoticeKind.LOGGED)
    if of_the_tier and split_tier_id(to) is not None:
        return await run_route(database, to, pending.notice.item_id)
    last_writer = None
    # a digest names its machine when it is made, and a stall goes to the tier set for it: who wrote their row last says nothing of where they go
    if pending.notice.kind not in (NoticeKind.DIGEST, NoticeKind.SLIPPING) and notice_route.remote_tab_of(to, machines) is None and split_tier_id(to) is not None:
        last_writer = notice_route.last_tab_writer(await asyncio.to_thread(read_service.events_of, database, pending.notice.item_id))
    return notice_route.route_of(to, last_writer, machines)


async def run_route(database: DeckDatabase, tier_id: str, item_id: int) -> NoticeRoute:
    """Where a notice of the run for the tier `tier_id` goes. A row last written by a tab of that tier goes as any notice of it does; a row last written
    from another tier (or by a tab nothing says the tier of) goes to this machine when the tier is here, else to the other one. A row of a book with
    a boundary goes to this machine."""
    machines = _config.AGENT_MESSAGE_PEERS
    if not machines or database.is_company:
        return NoticeRoute()
    events = await asyncio.to_thread(read_service.events_of, database, item_id)
    writer = notice_route.last_tab_writer(events)
    usual = notice_route.route_of(tier_id, writer, machines)
    if notice_route.remote_tier_of(tier_id, machines) is not None or (writer is not None and tier_of_writer(events, writer) == tier_id):
        return usual
    if _tier_is_here(tier_id):
        return NoticeRoute()
    return NoticeRoute(usual.machine or next(iter(machines)), tier=tier_id)


def tier_of_writer(events: Sequence[Event], writer_id: str) -> str | None:
    """The tier of the tab `writer_id`: what a line it wrote keeps, else the tier of the tab of this machine it is."""
    for event in reversed(events):
        if event.writer_id == writer_id and isinstance(tier_id := event.payload.get("by_tier"), str):
            return tier_id
    meta = sessions_meta.get(writer_id)
    return None if meta is None else make_tier_id(meta.agent_id, tab_tier(writer_id))


def _tier_is_here(tier_id: str) -> bool:
    """Whether this machine has a tab of the tier, or the agent and the folder to place one."""
    if tab_for(tier_id) is not None:
        return True
    parts = split_tier_id(tier_id)
    config = tier_agents().get(parts[0]) if parts is not None else None
    return parts is not None and config is not None and parts[1] in folder_tiers(Path(config["cwd"]).expanduser())


def _has_no_place_here(database: DeckDatabase, notice: Notice) -> bool:
    """Whether a notice of a book with a boundary has neither a tab nor a tier on this machine to go to. Such a book is never carried to the other
    machine, so nothing would ever take the notice."""
    to = notice.to
    if not database.is_company or main_tab_of(to) in sessions_meta:
        return False
    if is_remote_tab(to):
        return True
    named = notice_route.remote_tier_of(to, _config.AGENT_MESSAGE_PEERS)
    if split_tier_id(tier_id := named[1] if named is not None else to) is not None:
        return not _tier_is_here(tier_id)
    # a tab of this machine that is closed: what the operator settled goes on to the tier that asked (`notice_heir.py`)
    if notice.kind not in RESULT_KINDS:
        return True
    from backend.deck.doors import notice_heir  # noqa: PLC0415 (`notice_heir` reads this module)
    asking = notice_heir.asking_tier(database, to, notice.item_id)
    return asking is None or not _tier_is_here(asking)


def _give_up_unreached(database: DeckDatabase, pending: PendingNotice, **why: Any) -> None:
    """`pending_notice_service.give_up_unreached`, but for a notice about no row, which is given up with nothing written on the row it hangs on."""
    if is_about_no_row(pending.notice):
        pending_notice_service.give_up(database, pending.id)
        return
    pending_notice_service.give_up_unreached(database, pending, **why)


def _finish_unreached(book: str, database: DeckDatabase, pending: PendingNotice) -> bool:
    """Finish, unsent, a notice with no place on this machine (`_has_no_place_here`). → whether it did."""
    if not _has_no_place_here(database, pending.notice):
        return False
    _give_up_unreached(database, pending)
    logger.info("deck notice finished with no place on this machine book=%s notice=%s kind=%s", book, pending.id, pending.notice.kind.value)
    return True


async def _placed_holder(book: str, tier_id: str) -> str | None:
    """A tab placed for the tier itself (no tier above it, which could not close the row), None when this machine cannot."""
    from backend.deck.doors.tier_holder import named_tab  # noqa: PLC0415 (`tier_holder` reads this module)
    declaration = read_declarations().find(book)
    if declaration is None:
        return None
    try:
        return await named_tab([tier_id], declaration, may_place=True)
    except Exception:  # noqa: BLE001 (the notice stays owed and the patrol tries again)
        logger.warning("deck run: no tab could be placed for %s of book %s", party_in_log(tier_id), book, exc_info=True)
        return None


def tell(book: str, database: DeckDatabase, notices: Sequence[Notice]) -> list[str]:
    """Keep the notices as owed and send each in the background (a send may wake a tab, which takes a while). → who they name
    (the `to` of each). Called from the event loop."""
    return tell_claimed(book, database, run_service.claim_starts(database, notices))


def tell_claimed(book: str, database: DeckDatabase, claimed: Sequence[Notice]) -> list[str]:
    """`tell` for notices that already hold what the run adds to them (`run_service.claim_starts`)."""
    kept = pending_notice_service.keep_notices(database, _one_message_for_a_tier(_one_message_for_a_press(claimed)))
    for pending in kept:
        task = asyncio.get_running_loop().create_task(send_one(book, database, pending))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    return [pending.notice.to for pending in kept]


def _one_message_for_a_press(notices: Sequence[Notice]) -> list[Notice]:
    """The notices with each `unblocked` that would reach the tab a `did` reaches folded into that `did`, so that one press is one message.
    One that tells its holder to start a run row, or that Deck took its wait off, is kept apart: it says more than that the row may go on."""
    folded = list(notices)
    for did in [notice for notice in folded if notice.kind is NoticeKind.DID]:
        tab = tab_for(did.to)
        freed = [notice for notice in folded if notice.kind is NoticeKind.UNBLOCKED and not run_state.has_start_mark(notice) and not is_release(notice)
                 and tab is not None and tab_for(notice.to) == tab]
        if not freed:
            continue
        rows = ", ".join(str(notice.item_id) for notice in freed)
        folded = [replace(did, detail=f"{did.detail}{FREED_BREAK}{rows}") if notice is did else notice for notice in folded if notice not in freed]
    return folded


def _one_message_for_a_tier(notices: Sequence[Notice]) -> list[Notice]:
    """The notices with the `unblocked` ones one write owes the same tier said as one, however many rows it freed (`freed_together`)."""
    freed: dict[str, list[Notice]] = {}
    for notice in notices:
        if notice.kind is NoticeKind.UNBLOCKED:
            freed.setdefault(notice.to, []).append(notice)
    several = {to: group for to, group in freed.items() if len(group) > 1}
    merged = [notice for notice in notices if not (notice.kind is NoticeKind.UNBLOCKED and notice.to in several)]
    for group in several.values():
        merged.append(freed_together([run_state.without_start_mark(notice) for notice in group], [run_state.has_start_mark(notice) for notice in group]))
    return merged


def _any_line() -> bool:
    """Whether any account has a line: with none, nothing can be held."""
    from backend.account_fallback import fallback_settings  # noqa: PLC0415 (the account hold imports the fallback, which sends through the message route)
    from backend.account_hold import hold_settings  # noqa: PLC0415
    return bool(hold_settings.read_rules() or fallback_settings.read_rules())


def held_now(tab_id: str) -> bool:
    """Whether the account hold keeps the tab of this machine asleep now, no account being clear for it to run on: nothing is sent to it then. Blocking."""
    from backend.account_hold import hold_mail  # noqa: PLC0415 (as for `_any_line`)
    return _any_line() and hold_mail.no_account_clear(tab_id)


async def is_held(tab_id: str) -> bool:
    """`held_now` on the event loop."""
    # With no line on any account nothing is waited for between here and the typing.
    if not _any_line():
        return False
    return await asyncio.to_thread(held_now, tab_id)


async def send_one(book: str, database: DeckDatabase, pending: PendingNotice, *, unreachable: set[str] | None = None,
                   held: set[tuple[str, int]] | None = None) -> bool:
    """Send one owed notice. → True when the tab took it (it is marked delivered), or took it maybe (typed, its row did not
    show: marked delivered too). A notice with no tab to go to is left owed and not counted; one that failed is counted and
    left owed. A notice for the other machine is carried there (`unreachable` holds the machines that did not answer in this pass of the patrol: they are not called again, and a machine that
    does not answer now is added). One for a tab the account hold keeps asleep, on either machine, is left owed and not counted, and is added to `held`."""
    key = (str(database.path), pending.id)
    if key in _in_flight:
        return False
    _in_flight.add(key)
    try:
        if _drop_if_stale(book, database, pending) or _finish_unreached(book, database, pending):
            return False
        route = await route_of(database, pending)
        if route.machine is not None:
            return await _carry_one(book, database, pending, route, unreachable, held)
        return await _send_here(book, database, pending, held)
    finally:
        _in_flight.discard(key)


def _drop_if_stale(book: str, database: DeckDatabase, pending: PendingNotice) -> bool:
    """Give up, unsent, a notice whose row moved on since it was kept (the row is read just before the send). → whether it did. Read in the loop: a hop to a
    thread before the typing would let the end of a pass cancel the send."""
    found = (read_service.get_item(database, number) for number in rows_of(pending.notice))
    held = None
    if pending.notice.kind is NoticeKind.RUN_BLOCKED:
        held = run_service.still_held(database, pending.notice.item_id, run_state.blocked_numbers(pending.notice.detail))
    if (reason := stale_reason(pending.notice, {row.id: row for row in found if row is not None}, still_held=held)) is None:
        return False
    pending_notice_service.give_up(database, pending.id)
    logger.info("deck notice dropped unsent book=%s notice=%s kind=%s: %s", book, pending.id, pending.notice.kind.value, reason)
    return True


async def _send_here(book: str, database: DeckDatabase, pending: PendingNotice, held: set[tuple[str, int]] | None) -> bool:
    """Send an owed notice to a tab of this machine: the tab it names, or the tab of the tier it names (False, owed and not counted, when there is none).
    What the operator settled goes to the tier of a tab that is closed (`notice_heir.py`)."""
    from backend.deck.doors import notice_heir  # noqa: PLC0415 (`notice_heir` reads this module)
    tab_id = tab_for(pending.notice.to)
    if tab_id is None and pending.notice.kind in RESULT_KINDS:
        tab_id = await notice_heir.heir_tab(book, database, pending)
    blocked = pending.notice.kind is NoticeKind.RUN_BLOCKED and run_state.reader_holds_a_row(pending.notice.detail)
    if tab_id is None and (run_state.asks_to_start(pending.notice) or blocked):
        tab_id = await _placed_holder(book, pending.notice.to)
    if tab_id is None:
        return False
    if await is_held(tab_id):
        if held is not None:
            held.add((str(database.path), pending.id))
        return False
    try:
        forms = await run_forms(database, pending.notice)
        notice = await logged_door.for_tab(book, pending.notice, tab_id)
        await deliver_or_keep(tab_id, notice_text(notice, book, forms, await closed_words_door.for_tab(book, database, pending.notice, tab_id)))
    except BackendStopping:
        return False
    except Exception as error:  # noqa: BLE001 (a failed send is counted and tried again by the patrol, whatever it was)
        if not _may_have_arrived(error):
            logger.warning("deck notice not delivered book=%s notice=%s to=%s: %s", book, pending.id, tab_id, error)
            await asyncio.to_thread(pending_notice_service.count_failed_try, database, pending.id)
            return False
        # Typed, and its row did not show: it may be in the tab, and a notice sent again would be read twice, while one
        # that did not arrive is made up for by the next notice or the tab's own reading of the row.
        logger.warning("deck notice typed but its arrival was not confirmed, counted as delivered book=%s notice=%s to=%s",
                       book, pending.id, tab_id)
    await _mark_delivered_for_sure(database, pending, tab_id)
    logger.info("deck notice delivered book=%s notice=%s kind=%s to=%s", book, pending.id, pending.notice.kind.value, tab_id)
    return True


async def _carry_one(book: str, database: DeckDatabase, pending: PendingNotice, route: NoticeRoute, unreachable: set[str] | None,
                     held: set[tuple[str, int]] | None) -> bool:
    """Carry an owed notice to the other machine (`notice_relay/notice_carry.py`): delivered there → marked delivered; refused → counted, owed, and the log
    says why; refused for good → finished, and its rows say so; no answer → owed and not counted (it was not refused: the next pass carries it), and the machine is left alone for the rest of this pass; its tab held → owed and not counted, added to `held`; a tier the other machine has no tab for → sent to this machine's
    tab of the tier. What the operator settled for a tab the other machine does not have any more is owed to the tier of that tab from then on, and carried
    as that."""
    from backend.deck.doors import notice_heir  # noqa: PLC0415 (`notice_heir` reads this module)
    machine = route.machine or ""
    if unreachable is not None and machine in unreachable:
        return False
    try:
        worded = await logged_door.for_machine(book, pending.notice, machine)
        if worded != pending.notice:
            await asyncio.to_thread(pending_notice_service.reword, database, pending.id, worded.detail)
            pending = replace(pending, notice=worded)
        forms = await run_forms(database, pending.notice)
        closed = await closed_words_door.for_machine(book, database, pending.notice, machine)
        carried = await carry(book, pending, route, notice_text(pending.notice, book, forms),
                              closed=closed, text_with_closed=notice_text(pending.notice, book, forms, closed))
    except BackendStopping:
        return False
    if carried.outcome is Carried.NEVER:
        _give_up_unreached(database, pending, words=carried.words, refused=True)
        logger.warning("deck notice finished, %s will never take it book=%s notice=%s kind=%s: %s", machine, book, pending.id,
                       pending.notice.kind.value, carried.why)
        deck_wake.changed(book)
        return False
    if carried.outcome is Carried.UNREACHABLE:
        logger.info("deck notice stays owed, %s does not answer book=%s notice=%s", machine, book, pending.id)
        if unreachable is not None:
            unreachable.add(machine)
        return False
    if carried.outcome is Carried.HELD:
        logger.info("deck notice stays owed, its tab is held on %s book=%s notice=%s", machine, book, pending.id)
        if held is not None:
            held.add((str(database.path), pending.id))
        return False
    if carried.outcome is Carried.NO_TAB and route.tab is not None and pending.notice.kind in RESULT_KINDS:
        tier = await asyncio.to_thread(notice_heir.asking_tier, database, pending.notice.to, pending.notice.item_id)
        if tier is not None:
            to = f"{machine}:{tier}"
            await asyncio.to_thread(pending_notice_service.readdress, database, pending.id, to)
            again = replace(pending, notice=replace(pending.notice, to=to))
            return await _carry_one(book, database, again, NoticeRoute(machine, tier=tier), unreachable, held)
    if carried.outcome is Carried.NO_TAB and route.tier is not None:
        # a tier whose tab is on neither machine is told by whoever has one: this machine's tab of the tier, and owed (not counted) when it has none either
        return await _send_here(book, database, pending, held)
    if carried.outcome is not Carried.DELIVERED:
        logger.warning("deck notice not delivered book=%s notice=%s kind=%s to=%s on %s: %s", book, pending.id, pending.notice.kind.value,
                       party_in_log(route.tab or route.tier), machine, carried.why)
        await asyncio.to_thread(pending_notice_service.count_failed_try, database, pending.id)
        return False
    await _mark_delivered_for_sure(database, pending, None if carried.tab is None else f"{machine}:{carried.tab}")
    logger.info("deck notice delivered book=%s notice=%s kind=%s to=%s on %s", book, pending.id, pending.notice.kind.value, party_in_log(route.tab or route.tier), machine)
    return True


async def _mark_delivered_for_sure(database: DeckDatabase, pending: PendingNotice, taker: str | None) -> None:
    """`_mark_all_delivered_for_sure` of one notice."""
    await _mark_all_delivered_for_sure([(database, pending)], taker)


async def _mark_all_delivered_for_sure(lines: Sequence[tuple[DeckDatabase, PendingNotice]], taker: str | None) -> None:
    """Mark the notices of one message delivered so that the end of the loop (the end of a pass of `asyncio.run`, the stop of the backend) cannot drop the mark of a message that is in the tab.
    The marks are put to the pool as one job at once, with no wait before it, and shielded: a cancel that comes while it is queued or running leaves it to go on, and no
    notice is owed again (and typed a second time) by the next pass. The same job moves a row from a closed tab to `taker`, the tab that took the notice."""
    from backend.deck.doors import notice_heir  # noqa: PLC0415 (`notice_heir` reads this module)

    def settle() -> None:
        for database, pending in lines:
            pending_notice_service.mark_delivered(database, pending.id)
            if taker is not None:
                notice_heir.hand_over(database, pending, taker)

    await asyncio.shield(asyncio.get_running_loop().run_in_executor(None, settle))


def _may_have_arrived(error: Exception) -> bool:
    """Whether the refusal of the delivery says the notice may be in the tab (`agent_message_unconfirmed`)."""
    return (isinstance(error, HTTPException) and isinstance(error.detail, dict)
            and error.detail.get("code") == UNCONFIRMED_CODE)


def _still_owed(database: DeckDatabase, listed: PendingNotice) -> PendingNotice | None:
    """The line of the patrol's list as it is now: None when it was delivered or given up since it was listed (the sends ahead of it take a while), or is
    being sent."""
    if (str(database.path), listed.id) in _in_flight:
        return None
    return pending_notice_service.still_owed(database, listed.id)


async def _joined_tab(database: DeckDatabase, pending: PendingNotice) -> str | None:
    """The tab of this machine whose one message `pending` may go in, None for a notice that goes by itself."""
    if not resend_rules.is_joinable(pending.notice) or (await route_of(database, pending)).machine is not None:
        return None
    return tab_for(pending.notice.to)


async def _joined_text(tab_id: str, lines: Sequence[tuple[str, DeckDatabase, PendingNotice]]) -> str:
    """The one message of the notices `lines` for the tab `tab_id`: the block of each, the words of a closed row in the first that waited for it."""
    said: set[tuple[str, int]] = set()
    blocks = []
    for book, database, pending in lines:
        closed = [one for one in await closed_words_door.for_tab(book, database, pending.notice, tab_id) if (book, one.item_id) not in said]
        said.update((book, one.item_id) for one in closed)
        blocks.append(notice_text(pending.notice, book, closed=closed))
    return "\n".join(blocks)


async def _send_together(tab_id: str, lines: Sequence[tuple[str, DeckDatabase, PendingNotice]], held: set[tuple[str, int]]) -> int:
    """Send the owed notices `lines` (`(book, database, notice)`) of the tab `tab_id` as one message: each block as it would go alone, oldest first. All are
    marked delivered when the tab took it (or took it maybe), all stay owed and are counted when it did not; a held tab leaves them owed, not counted, and in `held`.
    → how many were delivered."""
    if await is_held(tab_id):
        held.update((str(database.path), listed.id) for _, database, listed in lines)
        return 0
    claimed: list[tuple[str, DeckDatabase, PendingNotice]] = []
    try:
        for book, database, listed in sorted(lines, key=lambda line: resend_rules.age_order(line[2])):
            pending = _still_owed(database, listed)
            if pending is None or tab_for(pending.notice.to) != tab_id or _drop_if_stale(book, database, pending):
                continue
            _in_flight.add((str(database.path), pending.id))
            claimed.append((book, database, pending))
        if not claimed:
            return 0
        named = ", ".join(f"{book}:{pending.id}" for book, _, pending in claimed)
        try:
            await deliver_or_keep(tab_id, await _joined_text(tab_id, claimed))
        except BackendStopping:
            return 0
        except Exception as error:  # noqa: BLE001 (as for one notice: counted and tried again by the patrol)
            if not _may_have_arrived(error):
                logger.warning("deck notices not delivered notices=%s to=%s: %s", named, tab_id, error)
                for _, database, pending in claimed:
                    await asyncio.to_thread(pending_notice_service.count_failed_try, database, pending.id)
                return 0
            logger.warning("deck notices typed but their arrival was not confirmed, counted as delivered notices=%s to=%s", named, tab_id)
        await _mark_all_delivered_for_sure([(database, pending) for _, database, pending in claimed], tab_id)
        logger.info("deck notices delivered as one message notices=%s to=%s", named, tab_id)
        return len(claimed)
    finally:
        for _, database, pending in claimed:
            _in_flight.discard((str(database.path), pending.id))


async def _waits_for_a_held_tab(database: DeckDatabase, pending: PendingNotice, held: set[tuple[str, int]]) -> bool:
    """Whether the owed notice waits for a held tab: a send of this pass found it so, or the tab of this machine it goes to is held (one not tried in this pass)."""
    if (str(database.path), pending.id) in held:
        return True
    if (await route_of(database, pending)).machine is not None:
        return False
    tab_id = tab_for(pending.notice.to)
    return tab_id is not None and await is_held(tab_id)


async def _give_up_week_old(book: str, database: DeckDatabase, held: set[tuple[str, int]]) -> None:
    """Give up what has been owed for longer than `MAX_AGE`, except what waits for a held tab."""
    now = parse_time(database.now())
    for pending in await asyncio.to_thread(pending_notice_service.owed_notices, database):
        kept = parse_time(pending.created_at)
        if now is None or kept is None or now - kept <= pending_notice_service.MAX_AGE:
            continue
        if await _waits_for_a_held_tab(database, pending, held):
            continue
        await asyncio.to_thread(pending_notice_service.give_up, database, pending.id)
        logger.warning("deck notice given up book=%s notice=%s to=%s", book, pending.id, party_in_log(pending.notice.to))


async def _send_joined(joined: Mapping[str, Sequence[tuple[str, DeckDatabase, PendingNotice]]], unreachable: set[str], held: set[tuple[str, int]]) -> int:
    """Send what was gathered by tab: two notices or more as one message, one alone as itself. → how many were delivered."""
    delivered = 0
    for tab_id, lines in joined.items():
        if len(lines) > 1:
            delivered += await _send_together(tab_id, lines, held)
            continue
        book, database, listed = lines[0]
        if (pending := _still_owed(database, listed)) is not None:
            delivered += await send_one(book, database, pending, unreachable=unreachable, held=held)
    return delivered


async def resend_owed(make_notices: MakeNotices | None = None) -> int:
    """Send again what is owed in every declared book whose file is there, then give up what is a week old, so that the first pass after a long hold sends what
    waited it out. → how many were delivered. Called at the start of the backend and by the patrol. A refused notice is left until its wait is over, and the ones that
    may share a message are gathered over all the books and sent after the rest, one message for each tab. What `make_notices` then keeps is sent in this pass too,
    the same way, and a machine that did not answer is not called again for it."""
    delivered = 0
    unreachable: set[str] = set()
    held: set[tuple[str, int]] = set()
    books: list[tuple[str, DeckDatabase]] = []
    waiting: set[tuple[str, str]] = set()
    joined: dict[str, list[tuple[str, DeckDatabase, PendingNotice]]] = {}
    for declaration in read_declarations().books:
        if not declaration.database_file.is_file():
            continue
        database = await asyncio.to_thread(database_of, declaration)
        books.append((declaration.name, database))
        for listed in await asyncio.to_thread(pending_notice_service.owed_notices, database):
            if listed.notice.kind is NoticeKind.DIGEST:
                waiting.add((str(database.path), listed.notice.to))
            pending = _still_owed(database, listed)
            if pending is None or _drop_if_stale(declaration.name, database, pending) or _finish_unreached(declaration.name, database, pending):
                continue
            if not resend_rules.is_due(pending, parse_time(database.now())):
                # not tried while it waits out a refusal, yet what is made after the sends has to know that its tab is held
                if await _waits_for_a_held_tab(database, pending, held):
                    held.add((str(database.path), pending.id))
                continue
            if (tab_id := await _joined_tab(database, pending)) is not None:
                joined.setdefault(tab_id, []).append((declaration.name, database, pending))
            elif (again := _still_owed(database, pending)) is not None:  # read again: the route was looked up since
                delivered += await send_one(declaration.name, database, again, unreachable=unreachable, held=held)
    delivered += await _send_joined(joined, unreachable, held)
    for book, database in books:
        await _give_up_week_old(book, database, held)
    if make_notices is None:
        return delivered
    made: dict[str, list[tuple[str, DeckDatabase, PendingNotice]]] = {}
    for book, database, pending in await make_notices(held, waiting):
        if (tab_id := await _joined_tab(database, pending)) is not None:
            made.setdefault(tab_id, []).append((book, database, pending))
        else:
            delivered += await send_one(book, database, pending, unreachable=unreachable, held=held)
    return delivered + await _send_joined(made, unreachable, held)
