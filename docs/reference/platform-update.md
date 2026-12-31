# 道具の更新が止まっている知らせ

器 (道具をまとめて置く folder) の更新が、ある道具を最新にできないままになると、画面の上に黄色の帯が 1 行出ます
(`道具の更新が止まっています: <道具の名前> (<理由>) <時間>`、2 つ以上なら最後に `ほか <n>`)。押すと道具ごとに
`<名前>: <理由> ・ <時間>前から ・ <回数> 回` が下に開きます。閉じる釦は無く、更新が追いつけば自分で消えます。
画面が前に在る間、1 分ごとに読みます。

- **読む物**: `$AGENT_PLATFORM_ROOT/state/platform/update.json` の `repos.<名前>.stalled` (= `{"why", "since", "runs"}`)。書くのは器の更新で、
  client は読むだけです。`AGENT_PLATFORM_ROOT` が無ければ、根は `~/agent-platform` です。`why` の語の意味は器の repo の
  `README.md` の「How long a repository has been behind」にあります
- **口**: `GET /platform-update` が `{"stalled": [{"repo", "why", "since", "runs"}]}` を、長く続いている順に答えます
- **出す線** (`backend/peer_update/stalled_line.py`): 失敗は `since` から 1 時間。待てば進む物 (`ci-pending`・`restart-waiting`)
  は 3 時間。知らない語は失敗に数えます
- **何も出ない時**: 記録が無い・読めない・器が無い機械では、口は空の一覧を答え、帯は出ません
