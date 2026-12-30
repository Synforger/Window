# 別の機械のタブをこの画面に出す

別の機械の決まった階層のタブを、この機械の画面の一覧に並べ、開いて読み書きできます。画面はこの機械の backend にだけつなぎ、backend が相手の backend へ取り次ぎます。相手の機械の設定と code は変えません。

## 設定

[`agent_message_peers`](agent-messages.md) の相手に `show_tabs` を書きます。書かない相手のタブは出ず、動きは何も変わりません。

```json
"agent_message_peers": {
  "home": {
    "url": "https://home.example.ts.net",
    "address": "100.64.0.9",
    "show_tabs": {"agent": "agent_home", "as_agent": "agent_a", "tiers": ["normal", "tiers/A", "tiers/A/tiers/B"]}
  }
}
```

| 欄 | 意味 |
|---|---|
| `agent` | 相手の機械の agent の key。この agent のタブから選びます |
| `as_agent` | この機械の agent の key。画面の一覧はこの agent のタブとして並べ、声もこの agent の設定を使います |
| `tiers` | 出す階層 (`normal` か `tiers/<名前>`)。階層 1 つにつきタブは多くても 1 つです |

形の違う `show_tabs` はそれだけを捨てて、起動の時に警告を 1 行出します。相手との連絡は止まりません。

選ぶのは、その階層の印 (`tier_tab`) を持つタブです。子のタブとフォークは出ません。`normal` は印を持つタブが無い時に限り、`normal` で動くタブのうち一番古い物を出します。この機械に同じ id のタブが在る時は、この機械のタブが勝ちます。

## 画面に届く形

- `GET /sessions?peers=1` が、この機械の行の後ろに相手のタブの行を足します。行には `peer` (相手の名前) が付きます。印の無い `GET /sessions` は変わりません
- 流れ (`GET /stream/unified`) の overview の行には `peer` と `unreachable` が付きます。status の行は相手の値のままです
- 相手の一覧を 1 回も読めた事が無い間は、行は出ません。読めた後に相手が答えなくなった時は、最後の行を残して `unreachable: true` にし、作業中の印を消します。相手の流れから何か届けば (心拍も)、印は戻ります
- 選んだ行は state の folder の `peer_tabs.json` に残します。backend を再起動した直後も、一覧・overview・送り先は残した行で答えます。設定から外した相手と階層の行は使いません

相手に聞くのは、画面が 1 つ以上つながっている間だけです。一覧は始まりと 60 秒ごと、そして相手のタブの集まりか階層が変わった時に読みます。印のための流れを相手 1 台につき 1 本、会話を読む画面ごとに 1 本張ります。切れた流れは間を空けて (最長 30 秒) 張り直し、会話は切れた位置から続けます。

## 通る口

相手のタブの id が path か `session_id` に在る要求は、router に届く前に次の表で分けます。表に無い口は通りません。

| 口 | 扱い |
|---|---|
| `GET /jsonl/history/{id}` | 相手へ |
| `POST /pty/{id}/send`、`/pty/{id}/send-with-files` | 相手へ。`ide_window` は落とします |
| `POST /pty/{id}/send-raw-key`、`/pty/{id}/permission/answer` | 相手へ |
| `POST /sessions/{id}/wake`、`/sessions/{id}/seen` | 相手へ |
| `GET /file`、`/file/raw`、`/file/resolve` の `session_id={id}` | 相手へ (`path` と `session_id` だけ) |
| 流れの会話の購読、control の `jsonl` / `view` / `stop` / `subagents` | 相手の流れへ |
| `GET /sessions/{id}/voice`、`/sessions/{id}/voice/engine`、`POST /sessions/{id}/voice/transcription`、`POST`・`DELETE /sessions/{id}/voice/input` | この機械で答えます |
| 上に無い口の全部 (WebSocket も) | 断ります。相手へは何も送りません |

相手へ運ぶ header は `Content-Type`・`Accept`・`Idempotency-Key` と、条件付きの読み (`If-None-Match`・`If-Modified-Since`・`Range`) だけです。`Origin`・`Referer`・`Cookie`・`Authorization`・`Sec-*`・`X-Forwarded-*` は運びません。

声は聞き取りだけです。文字起こしはこの機械が `as_agent` の設定で行い、返事の読み上げ・電話の会話・言い終えを判定する model は使いません。

## 呼び手

相手のタブに届くのは画面だけです。この機械の program が直に打った要求 (127.0.0.1 から来て、tailscale serve の header が無い物) は、表のどの口でも断り、流れと `?peers=1` には相手の行を混ぜません。`Origin`・`User-Agent`・`X-Cpc-Program` を付けても通りません。

これは、うっかりと、番人が字を読めない形の打ち方を止める物です。tailscale serve の header を自分で偽る program は止め切れません。

## 誤り

| status と code | 意味 |
|---|---|
| `409 peer_tab_not_here` | この画面からは出来ない操作です。相手の機械の画面で行います |
| `403 peer_tab_screen_only` | この機械の program が直に打ちました |
| `503 peer_tab_unreachable` | 相手に繋がらず、何も届いていません |
| `504 peer_tab_unconfirmed` | 送った後に答えがありません。届いたかを確かめてください |

相手から来た `502` は、止まっている backend の手前で proxy が返した物として、答えが無かった時と同じに扱います (読みは 503、送りは 504)。ほかの誤りは、status と本文をそのまま返します。送りは自動で打ち直しません。
