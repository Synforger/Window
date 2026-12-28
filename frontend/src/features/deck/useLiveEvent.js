// The event of the open sheet as Google has it now: read once when the sheet of an event of a book that can be written opens, and read again every few seconds, for one
// minute at most, while a room has not answered or a meeting is being made. Nothing is read once the sheet is shut. Called by `EventSheet.jsx`.

import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchCalendarEvent } from './calendarApi.js'
import { isWaiting } from './eventDraft.js'

export const WAIT_POLL_MS = 3_000
export const WAIT_LIMIT_MS = 60_000

/**
 * @param {{ book: string, id: string, enabled: boolean, paused: boolean, initial: import('./calendarApi.js').CalendarEvent | null }} props
 *   `enabled`: the book can be written; `paused`: no reading again for now (a form is open); `initial`: the event as a write just answered it
 * @returns `live` (null until read), `code` (why the read failed) and `adopt`, which takes a newer event that a write or its refusal answered
 */
export function useLiveEvent({ book, id, enabled, paused, initial }) {
  const [state, setState] = useState({ live: initial, code: null })
  const [misses, setMisses] = useState(0)
  const until = useRef(null)
  const isRead = state.live !== null

  useEffect(() => {
    if (!enabled || isRead) return undefined
    const abort = new AbortController()
    fetchCalendarEvent({ book, id }, abort.signal).then(
      (body) => { if (!abort.signal.aborted) setState({ live: body.event, code: null }) },
      (error) => { if (!abort.signal.aborted) setState((was) => ({ ...was, code: error.code })) },
    )
    return () => abort.abort()
  }, [book, id, enabled, isRead])

  useEffect(() => {
    const { live } = state
    if (!enabled || paused || !live || !isWaiting(live)) return undefined
    until.current ??= Date.now() + WAIT_LIMIT_MS
    if (Date.now() + WAIT_POLL_MS > until.current) return undefined
    const abort = new AbortController()
    const timer = setTimeout(() => {
      fetchCalendarEvent({ book, id }, abort.signal).then(
        (body) => { if (!abort.signal.aborted) setState((was) => ({ ...was, live: body.event })) },
        () => { if (!abort.signal.aborted) setMisses((count) => count + 1) },
      )
    }, WAIT_POLL_MS)
    return () => {
      clearTimeout(timer)
      abort.abort()
    }
    // Every read sets a new `state`, also one that says the same, so the next one is set up.
  }, [book, id, enabled, paused, state, misses])

  // A newer event from a write starts a new minute of waiting.
  const adopt = useCallback((event) => {
    until.current = null
    setState({ live: event, code: null })
  }, [])

  return { ...state, adopt }
}
