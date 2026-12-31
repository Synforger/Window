// A read that meets the backend away, as for the seconds of a restart, waits for it and is made again, so that what
// was pressed meanwhile shows once it is back. Only for reads: a write could take effect twice. Used by the two doors
// of the screen's requests (`_common/api.js`, `transport/http.ts`).
//
// Away is: the proxy's own 502, 503 or 504 (a body with no `detail` or `code`), the 503 of a backend that is stopping,
// and no answer at all while the screen's connections are down. Every other answer is the backend's and is handed back.
import { retryDelayMs } from '../_common/reconnectTiming.js'
import { isConnected } from './connectionStatus.js'

// How long after its first try a read may still be made again: about three times the 3.5 s a restart of the backend
// takes to answer again in production. Past it the failure is the one the read would have had.
export const AWAY_WAIT_LIMIT_MS = 10_000
const GATEWAY_STATUSES = new Set([502, 503, 504])
const STOPPING_CODE = 'backend_stopping'

async function isAwayAnswer(response) {
  if (!GATEWAY_STATUSES.has(response.status)) return false
  const body = await response.clone?.().json().catch(() => null)
  if (body?.detail?.code === STOPPING_CODE) return true
  return body?.detail === undefined && body?.code === undefined
}

// `fetch` says TypeError when no answer came; a time limit or a cancel says AbortError and is not waited for.
const isUnanswered = error => error instanceof TypeError && !isConnected()

function pause(ms, signal) {
  return new Promise((resolve, reject) => {
    const cancel = () => { clearTimeout(timer); reject(new DOMException('The read was cancelled', 'AbortError')) }
    const timer = setTimeout(() => { signal?.removeEventListener('abort', cancel); resolve() }, ms)
    if (signal?.aborted) cancel()
    else signal?.addEventListener('abort', cancel, { once: true })
  })
}

/** → what `request()` answers or throws, after making it again for as long as the backend is away. */
export async function untilServed(request, { signal } = {}) {
  const startedAt = Date.now()
  for (let failedCount = 0; ; failedCount++) {
    let response
    let error = null
    try {
      response = await request()
    } catch (failure) {
      error = failure
    }
    const isAway = error ? isUnanswered(error) : await isAwayAnswer(response)
    const delay = retryDelayMs(failedCount)
    if (!isAway || Date.now() - startedAt + delay > AWAY_WAIT_LIMIT_MS) {
      if (error) throw error
      return response
    }
    await pause(delay, signal)
  }
}
