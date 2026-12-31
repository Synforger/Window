"""拡張 (= 別 repo のアプリ) の一覧 endpoint。

- GET /extensions : config.json の `extensions` を検証済みの形で返す

本体は拡張の中身を知らない。 返すのは名前・アイコン・置き場の path (= `/ext/<id>/`)・client と別の origin で
配る拡張の `https_port` と `local_url`・config の `urls` が持つ URL (= 全部のタブの物と、 段の行が当たる
タブの物)。 拡張への経路は Tailscale Serve が持つ (= backend は proxy しない)。 開く URL を組むのと、
届くかどうかの判定 (= path への HEAD。 別の origin の拡張は判定せずに出す) は frontend が行う。

別の機械のタブ (`backend/peer_tabs/`) を開いた画面は `?session_id=<そのタブ>` を付けて打ち、 要求はここへ来る前に
その機械の一覧を組む側 (`peer_tabs/peer_extensions.py`) へ回る。 ここへ `session_id` 付きで来るのはこの機械のタブ
だけで、 知らない id は 404 にする (= 一覧から消えた別の機械のタブに、 この機械の拡張を出さない)。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from backend._common.config import extensions
from backend._common.state import sessions_meta
from backend.accounts.tier_account_settings import row_of_tier
from backend.routes.favorites import of_this_machine
from backend.terminal.tab_tier import tab_tier

router = APIRouter()


@router.get("/extensions", dependencies=[Depends(of_this_machine)])
def list_extensions():
    """拡張の一覧を config の順で返す。 未設定なら空配列。"""
    return [_with_tab_urls(extension) for extension in extensions()]


def _with_tab_urls(extension: dict) -> dict:
    """Turn the rows by tier (`tier_urls`) into the address of each tab a row covers (`tab_urls`), so the screen picks
    by tab and the answer names no tier. The nearest tier with a row wins, as in the table of accounts by tier."""
    shown = dict(extension)
    rows = shown.pop("tier_urls", None)
    if rows is None:
        return shown
    tab_urls = {}
    for tab_id in list(sessions_meta):
        if url := row_of_tier(rows, tab_tier(tab_id)):
            tab_urls[tab_id] = url
    return {**shown, "tab_urls": tab_urls}
