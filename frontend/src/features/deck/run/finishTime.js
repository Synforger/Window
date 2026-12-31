// When the open rows of "Running" will be done: the later of two readings, the longest chain of time left along the dependencies, and the open rows at the pace
// rows were done in the last three hours. A row that waits for the operator or is stuck, and every row behind one, is in neither. Pure: the time now is
// handed in. Used by `runningPlan.js`.

import { orderByNeeds } from './railLayout.js'
import { asksOperator, hasHours, openNeeds } from './runRows.js'

const MS_PER_HOUR = 3_600_000
// How far back the pace is counted.
const PACE_WINDOW_MS = 3 * MS_PER_HOUR

/** The time a row still takes: its estimate, less the time since it was taken up while it is worked on. A row with no estimate counts as none. */
function msLeft(item, now) {
  if (!hasHours(item)) return 0
  const spent = item.state === 'doing' && item.state_at ? now - Date.parse(item.state_at) : 0
  return Math.max(0, item.estimate_hours * MS_PER_HOUR - spent)
}

/** How long from now a row cannot start because of the time it waits for. */
const msHeld = (item, now) => (item.wait_until ? Math.max(0, Date.parse(item.wait_until) - now) : 0)

/** The rows a row waits for that are read here: a book that is only named holds no row. */
const waitedFor = (row) => openNeeds(row).filter((need) => need.item).map((need) => need.key)

/** `rows` and every row they wait for, directly or through others, by key. */
function withWaited(index, rows) {
  const found = new Map()
  const todo = [...rows]
  while (todo.length > 0) {
    const row = todo.pop()
    if (found.has(row.key)) continue
    found.set(row.key, row)
    todo.push(...waitedFor(row).map((key) => index.get(key)))
  }
  return found
}

/**
 * @param {Map<string, import('./runRows.js').RunRow>} index every row (`indexRows`)
 * @param {{ open: import('./runRows.js').RunRow[], done: object[], start: number, now: number }} run `open` are the rows of running that are not done, `done`
 *   the items done since `start`
 * @returns {{ at: number | null, leftOut: number, unestimated: number }} `at` is null when neither reading gives a time; `leftOut` counts the open rows that are
 *   in neither, `unestimated` the counted ones the chain takes as no time
 */
export function finishTime(index, { open, done, start, now }) {
  const rows = withWaited(index, open)
  const needsOf = (key) => waitedFor(rows.get(key))
  const out = new Set()
  const ends = new Map()
  for (const key of orderByNeeds([...rows.keys()], needsOf).order) {
    const { item } = rows.get(key)
    const needs = needsOf(key)
    if (asksOperator(item) || item.run?.stuck || needs.some((need) => out.has(need))) {
      out.add(key)
      continue
    }
    ends.set(key, Math.max(msHeld(item, now), ...needs.map((need) => ends.get(need) ?? 0)) + msLeft(item, now))
  }
  const counted = open.filter((row) => !out.has(row.key))
  const chain = Math.max(0, ...counted.map((row) => ends.get(row.key)))
  // a run younger than the window has had only its own time to get rows done
  const since = Math.max(start, now - PACE_WINDOW_MS)
  const recent = done.filter((item) => Date.parse(item.done_at) >= since).length
  const pace = recent > 0 ? (counted.length * Math.max(0, now - since)) / recent : 0
  const left = Math.max(chain, pace)
  return { at: left > 0 ? now + left : null, leftOut: open.length - counted.length, unestimated: counted.filter((row) => !hasHours(row.item)).length }
}
