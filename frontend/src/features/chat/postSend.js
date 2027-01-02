// Posts one message or key to the backend's send door, and posts it again while the backend is away. An update restarts
// the backend: for the seconds it is gone the request fails, or the proxy in front of it answers 502. A screen that
// comes back to the front also sends on a connection iOS closed while it was behind, and that first request fails before
// it reaches the backend.
//
// Posted again: a request that got no answer, and a 502, 503 or 504 that is the proxy's own, which is one whose body is
// not JSON with `detail` or `code`. Every refusal of the backend carries one of the two (a peer tab's machine that is
// away or gave no answer, a backend that is stopping); those are handed back as they are, like any other answer. A
// backend that is stopping may have kept the key already, so posting its 503 again would read as typed.
//
// A message is safe to post again: the same `Idempotency-Key` goes with every try and the backend remembers typed keys
// without a time limit (`backend/terminal/send_dedup.py`), so it types a message at most once and answers a repeat with
// `deduped`. A request can also reach the backend and be typed while iOS cuts off only its answer, when the app goes
// behind right after sending; the repeat then comes once the app is in front again, however late.
//
// A key has no such guard (`isRepeatSafe: false`): it is posted again only while the proxy answers that it got nothing
// from the backend (502, 503). A request that just failed, or that the proxy gave up waiting on, may have arrived.
//
// A message may also be posted for as long as the machine is away (`keepUntil`): a restart of the whole machine for an
// update takes many minutes, and words handed back then are words the person has to send again one by one.
//
// Called by `useChatStream` for the text, attachment and key posts.
import { apiFetch } from '../../_common/api.js'

// The waits between the tries, 10 s in all. A restart takes the backend away for up to about 5 s (up to 3 s to stop and
// 1.8 s to start); the first wait also lets iOS bring the network back after the page comes to the front.
export const RETRY_WAITS_MS = [500, 1500, 1500, 1500, 2000, 3000]
// A try that ran into the request's own time limit has taken 10 s. This many of them end the post.
const MAX_TIMED_OUT_TRIES = 3
// With `keepUntil`: when the caller is told that the backend is away, and the wait between the tries from then on.
export const AWAY_AFTER_MS = 10_000
const AWAY_WAIT_MS = 3000
const GATEWAY_STATUSES = new Set([502, 503, 504])
/** The answers of the proxy that say the request did not get through to the backend. */
export const NOT_THROUGH_STATUSES = new Set([502, 503])

const wait = ms => new Promise(resolve => setTimeout(resolve, ms))

/** Whether the answer is the proxy's own and not the backend's. The body stays to be read by the caller. */
async function isProxyAnswer(response) {
  if (!GATEWAY_STATUSES.has(response.status)) return false
  const body = await response.clone().json().catch(() => null)
  return body?.detail === undefined && body?.code === undefined
}

/**
 * → the Response of the last try; throws the error of the last try when it got no answer; null when `isStillMeant`
 * said, before a try after the first, that the post is no longer wanted. `onTry` counts the tries, for the record of a
 * send that still failed. With `keepUntil` (a time) the waits do not end the post: it goes on until the backend answered
 * or that time came, and `onAway` is called once when the backend has been away for `AWAY_AFTER_MS`.
 */
export async function postSend(path, options, { waits = RETRY_WAITS_MS, onTry, isRepeatSafe = true, isStillMeant, keepUntil = 0, onAway } = {}) {
  let response = null
  let error = null
  let timedOutCount = 0
  const startedAt = Date.now()
  const isKept = () => Date.now() < keepUntil
  let isToldAway = false
  for (let attempt = 0; attempt <= waits.length || isKept(); attempt++) {
    if (attempt > 0) {
      if (isKept() && !isToldAway && (attempt > waits.length || Date.now() - startedAt >= AWAY_AFTER_MS)) {
        isToldAway = true
        onAway?.()
      }
      await wait(waits[attempt - 1] ?? AWAY_WAIT_MS)
      if (isStillMeant && !await isStillMeant()) return null
    }
    onTry?.(attempt + 1)
    try {
      response = await apiFetch(path, { ...options, method: 'POST', retry: 0 })
      error = null
    } catch (failure) {
      error = failure
      if (!isRepeatSafe) break
      if (failure?.name === 'AbortError' && ++timedOutCount >= MAX_TIMED_OUT_TRIES && !isKept()) break
      continue
    }
    if (!await isProxyAnswer(response)) break
    if (!isRepeatSafe && !NOT_THROUGH_STATUSES.has(response.status)) break
  }
  if (error) throw error
  return response
}
