# 続けられない誤りで止まったタブの知らせ

ログインが切れた時のように、続けての連絡を送っても同じ誤りに当たる止まりは、client が自分では続けられません。
この仕組みは、**そうして止まった事を、操作者と、連絡の送り主に知らせます。** 止まったタブを続けさせる事はしません。

設定はありません。全部のタブが対象です。一時の誤り (接続切れ・混雑など) は [API の誤りで切れたターンの続き](error-resume.md)、
使用量の上限は [上限が戻った時の続き](limit-resume.md) が受け持ちます。

## 知らせる誤り

会話の記録の最後が、次の `error` の誤りの行 (`type: "assistant"`・`isApiErrorMessage: true`。サブエージェントの行を除く)
の時に、タブは止まっていると見ます。後に何か行が来れば、止まりは消えます。[温め](cache-warm.md) のターンの誤りは数えません。

| `error` | 通知の題 | 種類 (`kind`) | まとめ方 |
|---|---|---|---|
| `authentication_failed` | Claude のログインが切れています | `login` | ログインごと |
| `billing_error` | 支払いの誤りで止まっています | `billing` | ログインごと |
| `oauth_org_not_allowed` | 組織の許可が無く止まっています | `organization` | ログインごと |
| `account_on_hold` | 口座が保留になっています | `account_on_hold` | ログインごと |
| `cloud_credential_error` | クラウドの認証で止まっています | `cloud_credential` | ログインごと |
| `model_not_found` | model が使えず止まっています | `model` | ログインごと |
| `server_error` (`apiError` が `tls_` で始まる、または `gateway_content_type`) | 証明書か中継の設定で止まっています | `network_setup` | ログインごと |
| `max_output_tokens` | 出力の上限で止まりました | `output_limit` | 止まりごと |
| `invalid_request` | 要求が拒まれて止まっています | `bad_request` | 止まりごと |
| それ以外 | API の誤りで止まっています | `unknown` | 止まりごと |

**ログイン**は、口座の設定ごとの `.claude.json` の `oauthAccount` で見分けます。同じログインの口座は 1 つに数えます。

## 操作者への通知

見回りは 60 秒ごとで、誤りの行から 30 秒たった止まりを知らせます。1 時間より古い止まりは知らせません (backend が長く
止まっていた時に、まとめて鳴らさないためです)。通知は登録済みの全部の端末へ送ります。本文は口座の表示名とタブの名前で、
押すとそのタブが開きます。開いたままの画面や、タブの通知の設定では抑えません。

「ログインごと」の種類は、**同じログインの同じ種類につき 1 回**だけ知らせます。そのログインのどれかのタブが、知らせた
後に誤りでない答えを返したら、次の止まりはまた知らせます。「止まりごと」の種類は、誤りの行 1 本につき 1 回です。

知らせた事は `backend/data/tab_stop_alerts.json` に残すので、backend を再起動しても 2 回は鳴りません。

## 送り主への知らせ

- **止まっているタブへ送った時**: 「ログインごと」の止まりが知らせ済みで、まだそのログインが戻っていない宛先へ送ると、
  返事に `stopped` (種類) が付き、`tabs send` は「宛先は止まっています」と出します。連絡は打たれます
- **連絡で始まったターンが止まった時**: 送り主へ、止まったタブの名前で `<tab-stopped kind="…">` の連絡を 1 通送ります。
  別の機械のタブへも、ふつうの連絡と同じ道 (検査を含む) で届きます。「ログインごと」の種類は、同じ送り主へ 1 回だけです。
  同じ機械の、同じ止まったログインのタブには送りません (起こしても同じ誤りで止まります)。この知らせで始まったターンが
  止まっても、知らせ返しはしません

## Deck などが読む口

`backend/tab_stop/stop_reason.py` の `stop_of(タブ)` / `stops()` が、止まりの理由と始まりの時刻を返します。
理由は、上の表の種類と、`usage_limit` (使用量の上限)・`hold_line` ([止める線](account-hold.md)) です。

## 見え方

```
tab stop: told the operator session=ses_0123456789ab account=personal kind=login stop=2f6c…
tab stop: told the sender session=ses_0123456789ab sender=ses_ba9876543210 kind=login
```
