import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './layout/index.css'
import App from './App.jsx'
import Terminal from './features/terminal/Terminal.jsx'
import ErrorBoundary from './layout/ErrorBoundary.jsx'
import { installPreloadRecovery } from './_common/preloadRecovery.js'
import { preloadConfirmStop } from './features/dialogs/index.js'
import { installListeners } from './transport/lifecycle.ts'
import { installUpdateChecks } from './_common/appUpdate.js'
import { getSnapshot as getVoiceSnapshot, subscribe as subscribeVoice } from './state/voice.js'
import { mayHoldWords, subscribe as subscribeVoiceInput } from './state/voiceInput.js'
import { subscribe as subscribeEphemeral, getSnapshot as getEphemeralSnapshot } from './state/ephemeral.js'
import { hasPendingSends, subscribePendingSends } from './state/pendingSends.js'

// transport lifecycle (= visibility / pagehide / pageshow / freeze) の配線。
// fg 復帰時の接続 bump + hidden 遷移時の offset flush はここが唯一の起点
// (= 2026-07-15 修正: 従来 installListeners はどこからも呼ばれない dead code で、
// fg 復帰の再接続は useChatStream の visibilitychange が肩代わりしていた。 unified
// transport 切替でその肩代わりを外した際、 起点ゼロになり「離席復帰でチャットが
// 凍る」 regression が出た)。
installListeners()

// Service Worker 登録 (Web Push 受信用)。
// iOS PWA は 16.4+ かつホーム画面追加済みでのみ Push を受け取れる。
// 未対応環境では何もしない。
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    // updateViaCache: 'none' で sw.js 自体を毎回 fresh fetch する。
    navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' })
      .catch(() => { /* noop */ })
  })
}

// 読み込み直すと消える、 手元の物の見張り。 選んだだけで送っていない添付 (= どのタブの物でも) が在る間と、 まだ答えの
// 返っていない送信 (= backend の入れ直しを待っている文やキー) が在る間と、 声の会話を開いている間 (= 読み込み直すとマイクと声が止まる) と、 入力だけの聞き取りが声を受けている間 (= 起動中・話している途中・
// 文字にしている途中) は、 読み込み直しを見送る。 入力だけが話を待っているだけの時は見送らない (= 点けたままにされるので、
// 待つと画面が古いまま残る)。
const unsent = {
  hasAny: () => (
    Object.values(getEphemeralSnapshot().attachments).some((items) => items && items.length > 0)
    || Object.keys(getVoiceSnapshot().phase).length > 0
    || mayHoldWords()
    || hasPendingSends()
  ),
  subscribe: (listener) => {
    const stopAttachments = subscribeEphemeral(listener)
    const stopVoice = subscribeVoice(listener)
    const stopVoiceInput = subscribeVoiceInput(listener)
    const stopSends = subscribePendingSends(listener)
    return () => { stopAttachments(); stopVoice(); stopVoiceInput(); stopSends() }
  },
}

// 開いたままの画面を新しい build へ移す配線 (= 前面へ戻った時と一定の間隔で更新を確かめ、
// 新しい build が載っていたら 1 回だけ読み込み直す)。 service worker の無い iPhone の app の中でも
// 付ける (= 確かめ方は入れ物で変わる。 中身は _common/appUpdate.js)。
installUpdateChecks({ unsent })

// A part loaded late that did not arrive (= its chunk left with a deploy, or the server is away) reloads the screen
// once the server answers (_common/preloadRecovery.js).
installPreloadRecovery({ unsent })

// The stop's confirm is loaded once the screen stands and is idle, so that it opens while the server is away.
window.addEventListener('load', () => {
  if (window.requestIdleCallback) window.requestIdleCallback(preloadConfirmStop)
  else setTimeout(preloadConfirmStop, 1000)
})

// ルーティング:
//   `?terminal=<id>`      → xterm.js single-shot (= debug / 直リンク用)
//   それ以外              → App (= chat UI、 受信 JSONL / 送信 tmux send-keys。
//                            生 xterm はタブ単位に ⋯メニューの「ターミナルで表示」 で切替)
const params = new URLSearchParams(window.location.search)
const terminalSessionId = (() => {
  const sid = params.get('terminal')
  return sid && sid.trim() ? sid.trim() : null
})()

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <ErrorBoundary>
      {terminalSessionId ? (
        <div style={{ position: 'fixed', inset: 0, background: '#0e0f12' }}>
          <Terminal sessionId={terminalSessionId} />
        </div>
      ) : (
        <App />
      )}
    </ErrorBoundary>
  </StrictMode>,
)
