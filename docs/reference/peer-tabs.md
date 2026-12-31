# 別の機械のタブをこの画面に出す

別の機械の決まった階層のタブと、その子のタブ・フォークを、この機械の画面の一覧に並べ、この機械のタブと同じ操作で使えます。画面はこの機械の backend にだけつなぎ、backend が相手の backend へ取り次ぎます。相手の機械の設定と code は変えません。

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
| `as_agent` | この機械の agent の key。画面の一覧はこの agent のタブとして並べ、声 (聞き取りと返事の読み上げ) もこの agent の設定を使います |
| `tiers` | 出す階層 (`normal` か `tiers/<名前>`)。階層 1 つにつき、その階層のタブは多くても 1 つです |

形の違う `show_tabs` はそれだけを捨てて、起動の時に警告を 1 行出します。相手との連絡は止まりません。

選ぶのは、その階層の印 (`tier_tab`) を持つタブです。`normal` は印を持つタブが無い時に限り、`normal` で動くタブのうち一番古い物を出します。選んだタブの子のタブとフォークは、その下の物も全部出し、`parent_id`・`child`・`tier`・`title` は相手の値のままです。選んでいないタブの子は出ません。この機械に同じ id のタブが在る時は、この機械のタブが勝ちます。

## 一覧の並び

相手のタブが階層の印を持って一覧に出ている階層では、いつもそのタブの行が階層の見出しになります。`tiers` にその階層を書いた事が、この画面ではその階層を相手の機械の物として見る、という宣言だからです。欄は足しません。

同じ階層で動くこの機械のタブ (子のタブとフォークも) は、見出しの下でなく、同じ agent の folder の一番下に出る、この機械の名前の folder に並びます。名前は [`machine_display_name`](config.md)、無ければ `machine_name` です。始めは畳まれています。

- `normal` では、階層の印を持つタブだけがこの folder へ移ります。「+ 新規会話」で作ったタブは今までの所に残ります
- 別の agent のタブ、相手のタブが一覧に無い階層のタブ、「その他」に入れたタブは動きません
- 相手がその階層のタブを閉じると、この機械のタブが元の見出しに戻ります。相手が答えないだけの間は、残した行が見出しのままです

## 画面に届く形

- `GET /sessions?peers=1` が、この機械の行の後ろに相手のタブの行を足します。行には `peer` (相手の名前) が付きます。印の無い `GET /sessions` は変わりません
- 相手の行の `agent_id` は `as_agent` です。`list_in_other` (「その他」に入れたか) は相手の値です。一覧の上の固定 (`pin`・`pin_folder`) はこの機械の一覧の物で、相手の固定は使いません (下の「一覧の上への固定」)
- フォーク・`PATCH`・口座の移しの答えは、一覧の行と同じ形 (`peer` 付き) に直して返します。フォーク・閉じる・変更の後は、答えを返す前に手元の行を直し、相手の一覧をすぐ読み直します
- 流れ (`GET /stream/unified`) の overview の行には `peer` と `unreachable` が付きます。status の行は相手の値のままです
- 相手の一覧を 1 回も読めた事が無い間は、行は出ません。読めた後に相手が答えなくなった時は、最後の行を残して `unreachable: true` にし、作業中の印を消します。相手の流れから何か届けば (心拍も)、印は戻ります
- 選んだ行は state の folder の `peer_tabs.json` に残します。backend を再起動した直後も、一覧・overview・送り先は残した行で答えます。設定から外した相手と階層の行は使いません

相手に聞くのは、画面が 1 つ以上つながっている間だけです。一覧は始まりと 60 秒ごと、そして相手のタブの集まりか階層が変わった時に読みます。印のための流れを相手 1 台につき 1 本、会話を読む画面ごとに 1 本張ります。切れた流れは間を空けて (最長 30 秒) 張り直し、会話は切れた位置から続けます。

## 一覧の上への固定

相手のタブも、この機械のタブと同じ表 (state の folder の `list_pins.json`) で固定し、1 つの folder の中で両方の順番を並べます。相手へは何も送りません。手元のタブと同じく、フォーク・子のタブと、階層のタブは固定しません。

相手のタブの固定が消えるのは、相手の一覧を読めて、そこに無いと分かった時と、この画面から閉じた時だけです。一覧をまだ読めていない時と、相手に繋がらない時は残ります。

## 新しいタブ

「+ 新規会話」の agent の一覧に、`show_tabs` の在る相手の機械を 1 行ずつ足します (相手の `agent` の名前と機械の名前。相手が答えない時の名前は `as_agent` の物)。選ぶと相手の機械の口座を聞き、2 つ以上なら選んでもらい、1 つ以下か聞けない時は相手の既定で作ります。作る要求は、画面が何を書いても `show_tabs.agent` のタブとして渡り、ほかに運ぶのは `account_id` と `title` だけです。

この画面から作ったタブは、階層の印が無くても一覧に出します (その子とフォークも)。作ったタブの id は `peer_tabs.json` に残し、この画面から閉じた時と、相手の一覧を読めてそこに無い時に忘れます。

## Deck の中の path

「あなたの番」に出る相手の機械の行では、見る物の釦と、引き出しの文の中の path は相手の機械の file を開きます。一覧に出している相手のタブ (行の持ち主のタブ、出していなければ同じ機械の別のタブ) を通して聞きます。その機械のタブを 1 つも出していない時は、この機械の file を開きに行きます。

## 通る口

画面は、相手のタブにも自分のタブと同じ URL と本文で打ちます。相手のタブの id が path か `session_id` に在る要求は、router に届く前に次の表で分けます。表に無い口は通りません。タブの id を持たない口は、`?session_id=<相手のタブ>` を足すと相手へ行き、`path` と `session_id` だけが渡ります。まだ無いタブの口は、`?peer=<相手の名前>` で機械を指します。`show_tabs` の無い名前は断り、この機械では答えません。

| 口 | 扱い |
|---|---|
| `GET /jsonl/history/{id}` (「チャットを再取得」もこの口) | 相手へ。相手の答えを 35 秒まで待ちます |
| `WS /ws/pty/{id}` (端末の画面) | 相手の同じ口へつなぎます (下の「端末の画面」) |
| `POST /pty/{id}/send`、`/pty/{id}/send-with-files` | 相手へ。`ide_window` は落とし、この画面の 🔊 が点いている間は本文の頭に `[aloud]` を付けます (下の「声」) |
| `POST /pty/{id}/send-raw-key`、`/pty/{id}/permission/answer` | 相手へ |
| `POST /sessions/{id}/wake`、`/sessions/{id}/seen` | 相手へ |
| `POST /sessions/{id}/pin` | この機械で固定します (上の「一覧の上への固定」)。相手へは送りません |
| `PATCH /sessions/{id}` (名前・通知・口座の固定・子の口座・「その他」)、`DELETE /sessions/{id}` | 相手へ |
| `POST /sessions/{id}/fork`、`/sessions/{id}/restart`、`/sessions/{id}/account` | 相手へ |
| `GET`・`PUT /sessions/{id}/note` | 相手へ。保存の `If-Match` も運びます |
| `GET /sessions/{id}/subagents`、`/sessions/{id}/workflows/{run_id}/agents`、`/sessions/{id}/subagents/{agent_id}/transcript` | 相手へ |
| `GET /accounts?session_id={id}`、`GET /accounts?peer={name}` | 相手へ (相手の口座の一覧) |
| `POST /sessions?peer={name}` | 相手の `POST /sessions` へ (上の「新しいタブ」) |
| `GET /peer-tabs/agents` | この機械で答えます (新しいタブを作れる相手の一覧) |
| `GET /settings?session_id={id}` | 相手へ。返すのは `tier_accounts.tab_accounts` のそのタブの欄だけで、ほかの設定と階層の名前は運びません |
| `POST /tiers/close?session_id={id}` | 相手へ (本文はそのまま) |
| `GET /task-output?session_id={id}` | 相手へ |
| `GET /extensions?session_id={id}` | 相手の拡張の一覧を、このタブの分にして返します (下の「拡張」) |
| `GET`・`POST`・`DELETE /favorites?session_id={id}` | 相手へ。お気に入りは機械ごとの一覧で、相手のタブを開いている画面の ⭐・file の木・プレビューは相手の一覧を読み書きします。この機械に無い id の `session_id` は 404 にし、この機械の一覧は触りません |
| `GET /file`、`/file/raw`、`/file/resolve`、`/files/tree`、`/file/download/check` の `session_id={id}`、`PUT /file?session_id={id}` | 相手へ。どの path を読み書きできるかは、相手が自分の決まりで判定します |
| `GET /file/download?session_id={id}` | 相手へ。中身は溜めずに流します |
| `GET /file/open?session_id={id}` (HTML と資料) | この機械の `/file/peer-view/{id}/<相手の path>` へ回します (下の「相手の頁」) |
| `GET /file/peer-view/{id}/<path>` | 相手の `/file/view/<path>` へ。中身は溜めずに流します |
| 流れの会話の購読、control の `jsonl` / `view` / `stop` / `subagents` | 相手の流れへ |
| `GET /sessions/{id}/voice`、`/sessions/{id}/voice/engine`、`POST /sessions/{id}/voice/transcription`、`POST`・`DELETE /sessions/{id}/voice/input` | この機械で答えます |
| `POST /sessions/{id}/voice/utterances`、`/sessions/{id}/voice/synthesis`、`/sessions/{id}/voice/reading` | この機械で答えます (返事の読み上げ) |
| 上に無い口の全部 (ほかの WebSocket も) | 断ります。相手へは何も送りません |

相手へ運ぶ header は `Content-Type`・`Accept`・`Idempotency-Key` と、条件付きの読み (`If-None-Match`・`If-Modified-Since`・`Range`) と、メモの保存の `If-Match` だけです。`Origin`・`Referer`・`Cookie`・`Authorization`・`Sec-*`・`X-Forwarded-*` は運びません。答えは gzip で受け取り、ほどいて画面へ返します。

## 声

聞き取りも読み上げも、この機械が `as_agent` の声の設定と engine で行います。相手へは何も聞きません。

- `as_agent` が合成の engine を持てば、相手のタブにも 🔊 が出て、返事をこの機械で声にします。既定の engine は無いので、この機械の `agents.<as_agent>.voice` に [`engine` と `speaker`](voice.md) を書きます。書いていなければ聞き取りだけで、相手のタブには薄い 🔇 が出て、押すと足りない物を 1 行で言います
- 相手のタブは会話も通話も持ちません。声の会話の口・通話の口・言い終えを判定する model の口は閉じています。🎙 は入力欄へ書き足すだけです
- この画面のどれかの 🔊 がそのタブで点いている間は、相手へ渡す本文の頭に `[aloud]` を付けます。付け方は手元のタブと同じで、在る印は重ねず、`/`・`!`・`#` で始まる文には付けません。写真だけの送信にも付きます。人の文でない turn (別のタブからの連絡など) は相手の機械の中で始まるので、付きません

## 拡張

相手のタブを開いている間、🧩 の一覧と枠は相手の機械の拡張を出し、この機械の拡張は出しません。開いた枠は、タブを切り替えても畳むだけで残ります。

`GET /extensions?session_id=<相手のタブ>` の答えは、相手の一覧をそのタブの分にした物です。項は `id`・`title`・`icon`・`path`・`view`・`peer`・`url` で、ほかのタブの id と `local_url` は運びません。`url` はこの機械の backend が組む相手の側の絶対 URL で、次の順の最初の物です。

1. 相手の設定がそのタブの段に書いた URL
2. 相手の設定の、全部のタブの URL
3. `https_port` を持つ拡張は、相手の host 名とその port
4. ほかは、相手の `url` に置き場の path を足した物

`https_port` を持つ拡張は、相手の client の origin の URL を使いません。loopback の住所と、この画面を開いた host 名の住所は `url: null` にし、画面は「開けません」と出します。

4 の形の拡張は、backend が相手へ `HEAD` を 1 回打ち、2xx の物だけを出します (この機械の拡張を画面が確かめるのと同じです)。相手が一覧を返さない時は、空の一覧ではなく 503 を返し、画面は「取れなかった」の出し方にします。

## 端末の画面

この機械の backend が相手の `/ws/pty/{id}` へ WebSocket をつなぎ、文字と binary の frame を両向きに渡します。大きさの変更も同じ道です。片方が閉じると、もう片方も閉じます。

- 相手が自分で閉じた時 (通常の close か 4000 番台) は、相手の理由の frame と番号をそのまま返します
- 相手に繋がらない・途中で失った時は、`{"type": "error"}` の frame で知らせてから、番号 1013・理由 `peer_tab_unreachable` で閉じます。画面はいつも通り繋ぎ直します
- 相手から先読みするのは 4MB 以下の frame を 16 個までです

## 相手の頁

HTML と資料は、相手の folder の絶対 path を聞いてから、この機械の `/file/peer-view/{id}/…` で開きます。頁の隣の画像などの相対の path も、同じ口で相手へ届きます。この頁はこの機械の origin から配るので、この機械が `/file/view` と同じ sandbox の CSP を必ず付けます。相手の機械で [ページの origin](config.md) から開ける頁も、ここでは sandbox の形になり、保存箱と `fetch` は使えません。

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
