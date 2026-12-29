// How far a PJ has come, as the table says it. A PJ carries what Deck worked out from the rows under it (`progress` and `derived_state` of the row, the backend's rules/derived_progress.py).
// A theme has no state and no progress (it says how many rows under it are open and late), a row that
// carries nothing keeps its own state (a book of a machine that does not send them). No screen, no request.

import { isClosed } from '../boardData.js'

const DERIVED_LEVELS = new Set(['project'])

/**
 * The progress of a row: the one Deck gave a PJ, null for any other row.
 * @param {import('../boardData.js').Item} item
 * @returns {{ done: number, total: number, doing: number, waiting: number, todo: number, estimate_pct: number | null, actual_pct: number | null } | null}
 */
export function progressOf(item) {
  return DERIVED_LEVELS.has(item.level) ? item.progress ?? null : null
}

/**
 * The state a row shows: what Deck derived for a PJ that is open (`todo`, `doing`, `done_ready`), else the row's own state.
 * @returns {string} a state of a row, or `done_ready`
 */
export function shownStateOf(item) {
  if (isClosed(item) || !DERIVED_LEVELS.has(item.level)) return item.state
  return item.derived_state ?? item.state
}
