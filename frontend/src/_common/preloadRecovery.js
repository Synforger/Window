// What the screen does when a part loaded late did not arrive (Vite's `vite:preloadError`). There are two causes. A
// deploy removed the chunk of the build this screen runs: a reload heals it. Or the server is away, as for the seconds
// of a restart: a reload would put the proxy's error page over the screen and its conversation. So the screen is
// reloaded only once the server answers, and only while nothing unsent would be lost (the watch of the move to a new
// build). Installed by `main.jsx`.
import { apiFetch } from './api.js'
import { hardRefreshAppShell } from './appRefresh.js'

const RELOADED_AT_KEY = 'cpc_auto_refresh_at'
/** A part that fails this soon after such a reload is not healed by another: it is left to the error screen. */
export const RELOAD_GAP_MS = 60_000
// The waits between two looks at a server that does not answer: the first, doubled up to the last.
const FIRST_LOOK_MS = 1_000
const LAST_LOOK_MS = 15_000

const wait = ms => new Promise(resolve => setTimeout(resolve, ms))

async function isServed() {
  try {
    return (await apiFetch('/healthz', { cache: 'no-store', retry: 0 })).ok
  } catch {
    return false
  }
}

function reloadedRecently(win) {
  try { return Date.now() - Number(win.sessionStorage.getItem(RELOADED_AT_KEY) || 0) < RELOAD_GAP_MS } catch { return false }
}

function untilNothingUnsent(unsent) {
  if (!unsent.hasAny()) return Promise.resolve()
  return new Promise((resolve) => {
    const stop = unsent.subscribe(() => {
      if (unsent.hasAny()) return
      stop()
      resolve()
    })
  })
}

/** `unsent` = `{ hasAny, subscribe }`, what a reload would lose, as `installUpdateChecks` takes it. */
export function installPreloadRecovery({ unsent, win = window, reload = hardRefreshAppShell }) {
  let isWaiting = false
  const reloadOnceSafe = async () => {
    for (let pause = FIRST_LOOK_MS; ; pause = Math.min(pause * 2, LAST_LOOK_MS)) {
      await untilNothingUnsent(unsent)
      if (await isServed() && !unsent.hasAny()) break
      await wait(pause)
    }
    try { win.sessionStorage.setItem(RELOADED_AT_KEY, String(Date.now())) } catch { /* private mode */ }
    reload()
  }
  win.addEventListener('vite:preloadError', (event) => {
    if (reloadedRecently(win)) return
    // the screen takes it over: the failed import is not thrown
    event.preventDefault()
    if (isWaiting) return
    isWaiting = true
    reloadOnceSafe()
  })
}
