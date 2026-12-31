"""The words about a stopped tab: the push to the operator and the message to the tab whose message met the stop. Pure.

Used by `alert_patrol.py` and `expiry_alert.py`.
"""
from __future__ import annotations

from datetime import date

from backend.jsonl.jsonl_predicates import STOP_NOTICE_TAG
from backend.tab_stop import stop_kinds

_TITLES = {
    stop_kinds.LOGIN: "Claude のログインが切れています",
    stop_kinds.BILLING: "支払いの誤りで止まっています",
    stop_kinds.ORGANIZATION: "組織の許可が無く止まっています",
    stop_kinds.ACCOUNT_ON_HOLD: "口座が保留になっています",
    stop_kinds.CLOUD_CREDENTIAL: "クラウドの認証で止まっています",
    stop_kinds.MODEL: "model が使えず止まっています",
    stop_kinds.NETWORK_SETUP: "証明書か中継の設定で止まっています",
    stop_kinds.OUTPUT_LIMIT: "出力の上限で止まりました",
    stop_kinds.BAD_REQUEST: "要求が拒まれて止まっています",
    stop_kinds.UNKNOWN: "API の誤りで止まっています",
}
_LOGIN_HINT = "/login してください"
EXPIRY_TITLE = "Claude のログインが切れます"


def push_title(kind: str) -> str:
    return _TITLES.get(kind, _TITLES[stop_kinds.UNKNOWN])


def push_body(kind: str, account_name: str, tab_title: str) -> str:
    hint = f"。{_LOGIN_HINT}" if kind == stop_kinds.LOGIN else ""
    return f"{account_name}: 「{tab_title}」が止まっています{hint}"


def expiry_body(account_name: str, earliest: date | None) -> str:
    """`earliest` is the first day the login may end, None when it may end any day."""
    when = "いつ切れてもおかしくありません" if earliest is None else f"{earliest.month}/{earliest.day} から切れます"
    return f"{account_name}: {when}。{_LOGIN_HINT}"


def stop_notice(tab_id: str, kind: str) -> str:
    """The message that tells a sender its message met a stop."""
    return (f'<{STOP_NOTICE_TAG} kind="{kind}">\n'
            f"Sent by the client, not written by the tab {tab_id}: that tab is stopped on an error that no retry gets "
            f"past ({kind}). It did not act on your message and will not go on by itself until the operator has fixed "
            f"the cause and someone writes to it again. No reply is needed.\n"
            f"</{STOP_NOTICE_TAG}>")
