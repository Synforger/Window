// The talk of the row of an open sheet: read when the sheet opens, and read again every few seconds only while a line of it is on its way or waits for its answer. Nothing is read
// once the sheet is shut. Used by `SheetTalk.jsx`.

import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchRowTalks, postTalksSeen } from './talkApi.js'

// An answer is written at the end of a turn of the tab, which takes from seconds to minutes: a read every 4 seconds shows it soon after, at 15 small reads a minute.
export const TALKS_POLL_MS = 4_000

/**
 * @param {{ book: string, id: number } | null} row null for a row that has no talk (nothing is read)
 * @returns {{ talks: import('./talkApi.js').RowTalk[], failed: boolean, add: (talk: import('./talkApi.js').RowTalk) => void, reload: () => Promise<void> }}
 *   `failed` is true when the talk was never read; `add` puts a line just sent at the end before the next read brings it
 */
export function useRowTalks(row) {
  const book = row?.book
  const id = row?.id
  const [talks, setTalks] = useState(null)
  const [failed, setFailed] = useState(false)
  // Only the latest read is taken: one that left before a line was added would take the line away again.
  const latest = useRef(0)
  const abort = useRef(null)

  const reload = useCallback(async () => {
    if (!book) return
    const mine = ++latest.current
    abort.current?.abort()
    abort.current = new AbortController()
    try {
      const body = await fetchRowTalks({ book, id }, abort.current.signal)
      if (mine !== latest.current) return
      setTalks(body?.talks ?? [])
      setFailed(false)
    } catch {
      // what was read before stays; only a talk never read is said to have failed
      if (mine === latest.current) setFailed(true)
    }
  }, [book, id])

  useEffect(() => {
    reload()
    return () => {
      latest.current += 1
      abort.current?.abort()
    }
  }, [reload])

  const isWaiting = !!talks?.some((talk) => talk.state === 'sending' || talk.state === 'waiting')
  useEffect(() => {
    if (!isWaiting) return undefined
    let stopped = false
    let timer = null
    // the next read is timed from the end of the one before, so a slow backend is not asked twice at once
    const next = () => {
      timer = setTimeout(async () => {
        await reload()
        if (!stopped) next()
      }, TALKS_POLL_MS)
    }
    next()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [isWaiting, reload])

  // An answer drawn in front of the operator is seen: said to the backend once the screen is looked at (a sheet left open in a hidden tab has shown nothing).
  useEffect(() => {
    const unseen = (talks ?? []).filter((talk) => talk.unseen).map((talk) => talk.id)
    if (unseen.length === 0) return undefined
    const tell = () => {
      if (document.visibilityState !== 'visible') return
      document.removeEventListener('visibilitychange', tell)
      // a call that fails leaves the mark, and the next opening of the sheet says it again
      postTalksSeen({ book, id, talks: unseen }).catch(() => {})
    }
    document.addEventListener('visibilitychange', tell)
    tell()
    return () => document.removeEventListener('visibilitychange', tell)
  }, [talks, book, id])

  const add = useCallback((talk) => {
    latest.current += 1
    setTalks((before) => [...(before ?? []), talk])
  }, [])

  return { talks: talks ?? [], failed: failed && talks === null, add, reload }
}
