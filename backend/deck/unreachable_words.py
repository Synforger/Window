"""What is said when a machine that keeps a book did not give its answer: which book and machine, why, and what the caller is to do about it. Pure.
Used by `relay/relay_send.py` (the sentence of the refusal) and `cli/deck_text.py` (what `tabs deck` prints)."""
from __future__ import annotations

#: The reasons (`why` of `deck_book_unreachable` and of `unreachable_books`; `doors/peer_books.py` decides which)
WHY_WORDS = {
    "asleep": "眠っています",
    "backend_stopped": "backend が止まっています",
    "slow": "動いていますが、 答えが遅いので待つのをやめました",
    "error": "誤りを返しました",
    "not_given": "版が古く、 この読み書きの口がありません",
}
#: The reasons that may pass at once, so a read is typed again without waiting
PASSING = ("slow", "error")
#: What the serve in front of a backend answers when no backend takes the call, which the number of the error alone does not say
BAD_GATEWAY_STATUS = 502
BAD_GATEWAY_NOTE = "。 backend が止まっている時や起動し直している時にも出ます"

MAYBE_WRITTEN = "書けたかもしれません。 `tabs deck show` (足した行は `tabs deck list`) で確かめてから打ち直してください"
NOT_WRITTEN = "書いていません。 しばらくしてからもう一度打ち直してください"
READ_AGAIN = "もう一度打ってください"
READ_LATER = "しばらくしてからもう一度打ってください"


def why_words(why: object, status: object = None) -> str:
    """The reason `why` in words, with the HTTP status of the error the machine answered with."""
    words = WHY_WORDS.get(str(why), str(why))
    if why != "error" or not status:
        return words
    return f"{words} (HTTP {status}{BAD_GATEWAY_NOTE if status == BAD_GATEWAY_STATUS else ''})"


def unreachable_line(book: object, machine: object, why: object, last_seen: object, status: object = None) -> str:
    """The one line that says a book kept on the other machine could not be reached: which machine, why, when it was last seen."""
    seen = f"、 最後に見た時刻 {last_seen}" if last_seen else ""
    return f"帳面 {book} は {machine} の機械に在り、 {why_words(why, status)}{seen}"


def what_to_do(why: object, *, read: bool, sent: bool) -> str:
    """What the caller of a call that got no answer does next. `sent`: the call left, so a write may have been made there."""
    if read:
        return READ_AGAIN if why in PASSING else READ_LATER
    return MAYBE_WRITTEN if sent else NOT_WRITTEN
