// The way the operator came to the place the Deck screen shows: the seat they left from and each page opened after it, every place with how far down it was when it was left. From it a place that
// is come to is known for a new one (it begins at the top) or for one that is gone back to (it stands where it was left). Used by `usePageScroll.js`. No screen and no state of its own.

import { hashOf } from './pageState.js'

const SEAT_PREFIX = 'seat:'

/** @typedef {{ key: string, top: number }} Place `top` is how far down the place was scrolled, in px */

/**
 * The name of the place the screen shows: the page of a row, or the seat. The page of a book is the task seat.
 * @param {import('./pageState.js').Page | null} page
 * @param {string} pane the seat that stands open
 */
export function placeKey(page, pane) {
  if (page === null) return `${SEAT_PREFIX}${pane}`
  return page.kind === 'book' ? `${SEAT_PREFIX}tasks` : hashOf(page)
}

/**
 * → the way with the place `key` at its end: cut back to it when the way holds it, begun again from it for another seat, one place longer for another page.
 * @param {Place[]} trail
 * @param {string} key
 * @returns {Place[]}
 */
export function comeTo(trail, key) {
  const at = trail.findIndex((place) => place.key === key)
  if (at >= 0) return trail.slice(0, at + 1)
  const place = { key, top: 0 }
  return key.startsWith(SEAT_PREFIX) ? [place] : [...trail, place]
}

/** → the way with `top` kept for the place at its end. */
export function leftAt(trail, top) {
  return trail.map((place, at) => (at === trail.length - 1 ? { ...place, top } : place))
}
