# API の誤りで切れたターンの続き

Claude Code は、網や API の一時的な誤り (接続が切れた・応答が途中で切れた・時間切れ・5xx・混雑) を自分で何回か
打ち直し、途中で切れた応答も決まった回数までは自分で続けます。それでも通らないとターンを終わらせ、
`API Error: Connection lost mid-response. The response above may be incomplete.` のような誤りの行を残して、人が
打つまで止まります。上限の時と違い、後から自分で続ける予約はしません。この仕組みは、**そうして止まったタブに、
続けての連絡を送ります。** 眠っているタブは、この連絡で同じ会話のまま起きます。続けても同じ誤りで止まり続ける
時は、間を空けて打ち直し、決まった回数で諦めて、親のタブか操作者に 1 回知らせます。

ログインが切れて止まったタブは、ログインが戻った後に続けさせます ([ログインが戻った時の続き](#ログインが戻った時の続き))。

設定はありません。全部のタブが対象です。

## 続ける誤り

会話の記録の最後の行 (サブエージェントの行を除く) が、次の「続ける」の行の時に、タブは止まっていると見ます。
誤りの行は `type: "assistant"`・`isApiErrorMessage: true` を持ち、判定は文ではなく値だけで行います。

| `error` | 条件 | 中身 | 続けるか |
|---|---|---|---|
| `server_error` | 下の行以外 (`apiError` が無い・`connection_failed`・`computer_slept`・`stream_idle_timeout`・それ以外の値) | 接続切れ、応答の途中で切れた、時間切れ、5xx、混雑 | 続ける |
| `server_error` | `apiError` が `tls_` で始まる、または `gateway_content_type` | 証明書と中継の設定の誤り | 続けない (設定の直しが要る) |
| `rate_limit` | `apiErrorIsTransient` が真 | 一時の混雑 | 続ける |
| `rate_limit` | それ以外 | 使用量の上限 | 続けない ([上限が戻った時の続き](limit-resume.md) が受け持つ) |
| `invalid_request`・`authentication_failed`・`model_not_found`・`max_output_tokens`・`unknown` | ― | 要求・認証・model・出力の上限など | 続けない (続けても同じか、人の判断が要る) |

続けない誤りのうち上限でない物は、[続けられない誤りで止まったタブの知らせ](tab-stops.md) が操作者と送り主に知らせます。
そのうち `authentication_failed` は、下の [ログインが戻った時の続き](#ログインが戻った時の続き) の対象です。

誤りの行の後に何か行が来れば、止まりは消えます。人の発話、連絡、道具の結果、Esc の中断の行
(`[Request interrupted by user]`)、Claude Code が自分で続ける時の隠れた行 (`isMeta`)、誤りでない答えです。

## 送る時と待つ時

見回りは [自動の入れ替え](rollover.md) と同じ 60 秒ごとで、止まったタブごとに上から順に見ます。

| 何か | すること |
|---|---|
| 誤りの行が 1 時間より古い | 送らない (backend が長く止まっていた時の古い止まりで、まとめて起こさない) |
| program に聞かれる用のタブ ([ask.md](ask.md))・報告を終えた子・[止める線](account-hold.md) で止めたタブ・動ける口座が無いタブ・別の続けての連絡を持つタブ ([口座の移し替え](account-fallback.md) の借りか、止めている間に預かった連絡) | 送らない (それぞれの仕組みが続けさせる) |
| Claude が動いていない、眠ってもいないタブ | 送らない (このために起動はしない) |
| 起きていて区切りにいない (答えの途中・裏の仕事。Claude Code は答え終えた後も数分は仕事中に見える) | 待つ |
| 続けての連絡を送ってから 3 分たっていない | 待つ (届けば、その発話の行で止まりが消える) |
| 送ってから 3 分たっても止まりが同じ | 届かなかったと見て、もう 1 回だけ送る。2 回送っても同じなら諦める |
| 連続の数が 3 | 待たずに諦める |
| 誤りの行から、連続の数で決まる待ちがたっていない | 待つ |
| それ以外 | 送る |

**連続の数**は、記録の終わりから数えて、この仕組みの連絡で始まったターンが、また続ける誤りで終わった回数です。
途中まで答えを書いてから切れたターンも数えます (途中で切れた応答は、必ず前半を書いてから誤りの行を書くので、
数えないと、切れ続ける障害の間ずっと送り続けます)。人の発話や別の連絡でターンが始まると 0 に戻ります。裏の仕事の
終わりの知らせ (`origin.kind: "task-notification"`) では戻りません。記録から毎回数え直すので、backend を
再起動しても変わりません。

| 連続の数 | 誤りの行から送るまでの待ち |
|---|---|
| 0 (最初の誤り) | 30 秒 |
| 1 | 5 分 |
| 2 | 15 分 |
| 3 | 諦める |

眠っているタブで、起こすと別の口座になる時は、タブを押さえる前に移します
([続きを送るための移し](account-fallback.md#続きを送るための移し))。ログインの続きは、Claude の居ないタブも同じように移します。

送る直前に、タブを ([口座の移し替え](account-fallback.md) などと共通の印で) 押さえ、記録を読み直して判定し直します。
同じ見回りの間に別の仕組みが先に連絡を送っていれば、止まりは消えているので送りません。移したタブは記録を読み直さず、
移す前に読んだ止まりに答えます。

連絡は、client の連絡の 1 行目で始まります。誤りの文は API や中継が返した物なので、封筒の札に似た文字列は潰します。

```
Sent by the client (the operator did not type this):
<api-error-resume error="server_error" cause="connection_failed" streak="0">
Your last turn ended on an API error, so what you wrote before it may be incomplete. Carry on from where it stopped.
> API Error: Connection lost mid-response. The response above may be incomplete.
</api-error-resume>
```

`cause` は誤りの行の `apiError` (無ければ `streamCutCause`) で、`streak` は送る時の連続の数です。送ったことは、
タブの定義の `error_resumed` (誤りの行の uuid・送った時刻・送った回数。[data-schemas.md](data-schemas.md)) に
残します。

## 諦めた時

- 子のタブ: 親のタブへ、[止まった子の見回り](child-sessions.md#止まった子の見回り) と同じ連絡を `reason="api_error"`
  で 1 通送ります。見回りは、この仕組みが続けさせている間と、諦めて知らせた後は、その止まりについて黙ります
- それ以外のタブ: 操作者へ push を 1 通送ります。題はタブの名前、本文は誤りの文です

諦めた止まりは、タブの定義の `error_gave_up` に誤りの行の uuid で残し、2 回は知らせません。その後に人か別の連絡で
ターンが始まれば止まりは消え、次の誤りは連続の数 0 から数えます。

## ログインが戻った時の続き

ログインが切れると、そのログインのタブは次の発話で 1 本ずつ `authentication_failed` の誤りで止まります。どこかで
`/login` すると、この仕組みが、止まったタブに続けての連絡を 1 本ずつ送ります。支払い・組織・保留・中継の設定などの
ほかの続けられない誤りは、戻ったかを読めないので対象にしません。

**ログインは設定の folder (`CLAUDE_CONFIG_DIR`) ごと**に見ます。認証が folder ごとに別に保存されるためで、別の
folder の会話が答えていても、戻ったとは数えません。見るのは、そのタブが今答える口座の folder です。

**「戻った」**は、その folder の `claude auth status` (JSON) が `loggedIn` 真で、`loginExpiresAt` が誤りの行より後で、
今より先の時です。欄が無い・読めない・時間切れは「分からない」で、何もしません。命令を打つのは、対象の止まりが在る
folder だけで、5 分に 1 回までです。止まったタブが無ければ 1 回も打ちません。命令の出力には口座のメールなどが
載るので、読むのはこの 2 つの欄だけで、出力は log にも file にも残しません。

見回りは上の続きと同じ loop です。止まったタブごとに、上の行から当てます。

| 何か | すること |
|---|---|
| 誤りの行が 24 時間より古い・program に聞かれる用のタブ・報告を終えた子・[温め](cache-warm.md) のターンの誤り | 対象にしない |
| 止める線で止めたタブ・別の続けての連絡を持つタブ | 送らない (それぞれの仕組みが続けさせる) |
| 今いる口座が使用量の線の上か、分からない | 送らず、印も付けない。線が下がった後の見回りで送る |
| folder のログインが戻っていないか、分からない | 何もしない |
| この `loginExpiresAt` で送った後に、その folder のタブがまた `login` の誤りで止まった | その値では、どのタブにも送らない (取り消されたログインは期限が先のまま失敗するため) |
| この `loginExpiresAt` で、このタブに 1 回送った | 送らない |
| 答えの途中・許可の窓・通話・入力欄に打ちかけの文 | 次の見回りまで待つ |
| 同じ folder に送った直後で、相手がまだ答えていない (3 分まで) | 待つ (そのログインが通るかがまだ分からない) |
| それ以外 (起きている・眠っている・Claude が居ない) | 送る |

- **1 回の見回りで送るのは全体で 1 本**で、誤りが新しいタブからです。長く待ったタブを起こすと会話の全体をキャッシュに
  書き直すので、一度には起こしません。使用量は送る直前に読み直します
- 打てなかった (`not_typed`) タブは印を戻し、ほかのタブの後ろに回します
- 予約 (起こす約束・cron)、裏の命令、[自動の入れ替え](rollover.md) の締めの途中は、送るのを止めません
- 口座の線の上のタブを、この連絡のために別の口座へ移すことはしません。移した先から本来の口座へ戻るのは妨げません
- `/login` を打ったタブは Claude Code が自分で打ち直すので、止まりが消えて対象から外れます

連絡は次の形です。

```
Sent by the client (the operator did not type this):
<login-resume error="authentication_failed">
ログインが戻りました。止まった所から続けてください。もう要らない仕事なら、そう 1 行で返して終えてください
</login-resume>
```

送ったことは、打つ前にタブの定義の `login_resumed` (誤りの行の uuid `stop`・`loginExpiresAt` の時刻 `expires_at`・
folder `folder`・打った時刻 `at`・その後にまた誤りになったか `failed`) に残します。

`login` の誤りで止まっているタブに、ほかの連絡は次のようになります。どちらも、この仕組みが受け持つ間 (誤りから
24 時間と、この連絡を打った直後) だけです。

- [上限が戻った時の続き](limit-resume.md) は送りません。続きの借りは残り、この連絡で動いた後に消えます。24 時間を
  超えた止まりには、今までどおり 1 回送ります
- [止まった子の見回り](child-sessions.md#止まった子の見回り) は親へ知らせません (親が仕事を立て直すと二重になるため。
  操作者へは [止まりの知らせ](tab-stops.md) が出ています)

## 見え方

backend の log に出る行です。

```
error resume: session=ses_0123456789ab stop=2f6c… cause=connection_failed streak=0 asleep=0 sent=True sent_count=1
error resume: gave up session=ses_0123456789ab stop=2f6c… streak=3 sent_count=1 told=operator
login resume: session=ses_0123456789ab stop=2f6c… asleep=1 sent=delivered
login resume: the sign-in did not hold session=ses_0123456789ab stop=2f6c…
login resume: the login was not read account=personal reason=timed out
login resume: the login status has no loginExpiresAt account=personal
```

## 動かない時

| 見えること | 原因 |
|---|---|
| 誤りで止まったのに送られない | 誤りの値が「続けない」の行 / 上の表で送らないタブ / 区切りに来ていない (`caffeinate` が残る数分) / 誤りの行が 1 時間より古い |
| 送られたのに止まったまま | 誤りが続いている。待ちを空けて送り直し、連続の数 3 で諦めて知らせる |
| ログインし直したのに続かない | 上の [ログインが戻った時の続き](#ログインが戻った時の続き) の表で送らないタブ / `loginExpiresAt` の欄が Claude Code の版で無くなった (1 日 1 回 log に出る) / 別の機械でログインした (見るのはこの機械の folder だけ) |
| 眠っているタブが起きない | `error resume: … sent=False` と、`client message:` の警告を見る (起動できなかった、または入力を受けられなかった)。2 回目でも届かなければ諦めて知らせる |
