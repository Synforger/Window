// Reads one `GET` of the backend for a part of the screen that shows how the machine stands now: once when the screen
// comes to the front and every minute while it stays there. What these parts show changes by the minute at the fastest,
// so a faster read would only answer the same. Nothing is read while the screen is hidden. A failed read keeps the last
// answer, so a network blip does not make what is shown blink.

import { useEffect, useState } from 'react'
import { apiFetch } from './api.js'

export const FRONT_POLL_INTERVAL_MS = 60_000

const NOTHING_READ = { answer: null, readAt: null }

/** The last answer of `GET <path>` with the time it was read (epoch ms), so that what is shown can say how long ago
 *  something in it began without reading the clock while drawing; both null before the first answer. */
export function useFrontRead(path) {
  const [last, setLast] = useState(NOTHING_READ)
  useEffect(() => {
    if (typeof document === 'undefined') return undefined
    let isMounted = true
    let timer = null
    const read = async () => {
      try {
        const response = await apiFetch(path)
        if (!response.ok) return
        const body = await response.json()
        if (isMounted) setLast({ answer: body, readAt: Date.now() })
      } catch {
        // A failed read keeps the last answer (see the file's head)
      }
    }
    const start = () => {
      if (timer != null) return
      read()
      timer = setInterval(read, FRONT_POLL_INTERVAL_MS)
    }
    const stop = () => {
      if (timer != null) { clearInterval(timer); timer = null }
    }
    const onVisibility = () => { document.hidden ? stop() : start() }
    if (!document.hidden) start()
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      isMounted = false
      stop()
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [path])
  return last
}

/** The last answer of `GET <path>` alone, or null before the first answer. */
export function useFrontPoll(path) {
  return useFrontRead(path).answer
}
