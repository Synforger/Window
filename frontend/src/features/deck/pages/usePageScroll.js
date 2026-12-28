// Where a place of the Deck screen stands when it is come to: a page that is opened begins at the top, and one that is gone back to stands where it was left (`pageTrail.js`). All the places
// share one scrolling element, which would otherwise keep the number of the place before. Used by `DeckScreen.jsx`.

import { useEffect, useLayoutEffect, useRef } from 'react'
import { comeTo, leftAt } from './pageTrail.js'

// What a page shows is partly read after it is drawn (its timeline, its questions), so the place it was left at may be out of reach at first: how long it is waited for.
const REACH_WAIT_MS = 5000
// What the operator does to move the screen themselves, which ends the wait.
const OWN_MOVES = ['touchstart', 'pointerdown', 'wheel', 'keydown']

/**
 * @param {{ current: HTMLElement | null }} viewRef the element that scrolls
 * @param {string} key the place it shows (`placeKey`)
 */
export function usePageScroll(viewRef, key) {
  const trailRef = useRef([])
  const isReachingRef = useRef(false)

  useEffect(() => {
    const view = viewRef.current
    if (!view) return undefined
    const onScroll = () => { if (!isReachingRef.current) trailRef.current = leftAt(trailRef.current, view.scrollTop) }
    view.addEventListener('scroll', onScroll, { passive: true })
    return () => view.removeEventListener('scroll', onScroll)
  }, [viewRef])

  useLayoutEffect(() => {
    const view = viewRef.current
    if (!view) return undefined
    trailRef.current = comeTo(trailRef.current, key)
    const { top } = trailRef.current[trailRef.current.length - 1]
    // The browser rounds the number and stops it at the end of what there is to scroll.
    const reach = () => { view.scrollTop = top; return view.scrollTop >= top - 1 }
    if (reach() || !view.firstElementChild || typeof ResizeObserver === 'undefined') return undefined

    isReachingRef.current = true
    const observer = new ResizeObserver(() => { if (reach()) stop() })
    const timer = setTimeout(() => stop(), REACH_WAIT_MS)
    function stop() {
      isReachingRef.current = false
      observer.disconnect()
      clearTimeout(timer)
      for (const type of OWN_MOVES) view.removeEventListener(type, stop)
    }
    for (const type of OWN_MOVES) view.addEventListener(type, stop, { passive: true })
    observer.observe(view.firstElementChild)
    return stop
  }, [viewRef, key])
}
