// The order of dependencies among the rows of one heading (a heading of the table, a cell of the kanban, a list of chosen rows): the rows with nothing to wait for in the order of their due day, each followed at once
// by the rows that wait for it. A row that waits for several stands under the lowest of them. A row waits only for a row that is open and stands among the rows given: what is done, cancelled or under another
// heading is not counted, and a closed row waits for nothing. Rows that wait for each other in a ring stand together, by their due day. No screen, no request.

import { isClosed } from './boardData.js'

const DEPENDS = 'depends'

const itemOf = (row) => row.item ?? row
const dueOf = (row) => itemOf(row).deadline || itemOf(row).due || null

/** The nearest due day first and the rows with none last; a tie is left to the hand's place, then the number. */
export function byDueDay(a, b) {
  const [left, right] = [dueOf(a), dueOf(b)]
  if (left !== right) {
    if (!left || !right) return left ? -1 : 1
    return left < right ? -1 : 1
  }
  return (itemOf(a).position ?? 0) - (itemOf(b).position ?? 0) || itemOf(a).id - itemOf(b).id
}

/** For each row, the places (in `rows`) of the rows that wait for it. A line with no `book` ties rows of one book only. */
function waitingOn(rows, links) {
  const placesOfId = new Map()
  rows.forEach((row, at) => {
    const { id } = itemOf(row)
    placesOfId.set(id, [...(placesOfId.get(id) ?? []), at])
  })
  const placeOf = (id, book) => placesOfId.get(id)?.find((at) => book === undefined || itemOf(rows[at]).book === book)
  const after = rows.map(() => new Set())
  for (const link of links) {
    if (link.kind !== DEPENDS || link.other_id == null) continue
    const [waiting, first] = [placeOf(link.item_id, link.book), placeOf(link.other_id, link.book)]
    if (waiting === undefined || first === undefined || waiting === first) continue
    if (!isClosed(itemOf(rows[waiting])) && !isClosed(itemOf(rows[first]))) after[first].add(waiting)
  }
  return after
}

/** The places reached from `start` along `after`. */
function reachedFrom(after, start) {
  const reached = new Set()
  const stack = [start]
  while (stack.length > 0) {
    for (const next of after[stack.pop()]) {
      if (reached.has(next)) continue
      reached.add(next)
      stack.push(next)
    }
  }
  return reached
}

/** The rows that wait for each other as one group each (a row in no ring is a group of its own), in the order `rows` has them. */
function ringsOf(after) {
  const reached = after.map((_, at) => reachedFrom(after, at))
  const groupOf = new Array(after.length).fill(null)
  const groups = []
  after.forEach((_, at) => {
    if (groupOf[at] !== null) return
    const members = [at, ...[...reached[at]].filter((other) => other !== at && reached[other].has(at)).sort((a, b) => a - b)]
    for (const member of members) groupOf[member] = groups.length
    groups.push(members)
  })
  return { groups, groupOf }
}

/**
 * @template T
 * @param {T[]} rows the rows of one heading: rows of a book, or anything that holds one as `item`
 * @param {{ kind: string, item_id: number, other_id: number | null, book?: string }[]} links the lines of their books (`item_id` waits for `other_id`); rows of several books need each line to name its `book`
 * @param {(a: T, b: T) => number} [compare] the order of the rows that do not wait for each other (the due day unless given)
 * @returns {T[]} the rows in the order of dependencies (a copy)
 */
export function dependsOrder(rows, links, compare = byDueDay) {
  const sorted = [...rows].sort(compare)
  const after = waitingOn(sorted, links)
  const { groups, groupOf } = ringsOf(after)
  // how many groups each group still waits for, and the groups that wait for it (in the order of the rows)
  const next = groups.map((members, group) => [...new Set(members.flatMap((at) => [...after[at]].map((other) => groupOf[other])))].filter((other) => other !== group).sort((a, b) => a - b))
  const left = groups.map(() => 0)
  for (const followers of next) for (const follower of followers) left[follower] += 1

  const ordered = []
  const place = (group) => {
    ordered.push(...groups[group].map((at) => sorted[at]))
    for (const follower of next[group]) {
      left[follower] -= 1
      if (left[follower] === 0) place(follower)
    }
  }
  // the groups that wait for nothing are told before any is placed: placing one brings others down to nothing to wait for
  const roots = groups.map((_, group) => group).filter((group) => left[group] === 0)
  for (const root of roots) place(root)
  return ordered
}
