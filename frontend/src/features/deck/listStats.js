// What a goal, a project, a task shows besides its own fields, worked out from every row of the book: how many of the rows below it
// are done and what holds a task back. No sum of shares is made here (a row carries its own, account by account: `accountUse.js`). No screen, no request.

import { childrenByParent, isClosed } from './boardData.js'
import { holderOf } from './holderLabel.js'
import { tierResolver } from './tierId.js'

/** @typedef {{ groups: Map<number | null, import('./boardData.js').Item[]>, byId: Map<number, import('./boardData.js').Item>, links: object[], tierOf: (item: object) => import('./tierId.js').Tier | null }} BookFacts */

/** The lookups every figure below is worked out from, made once for a book as it is read. */
export function bookFacts(book) {
  return { groups: childrenByParent(book.items), byId: new Map(book.items.map((item) => [item.id, item])), links: book.links || [], tierOf: tierResolver(book.items) }
}

/** How many rows of `level` under `item` are done out of all of them (cancelled rows are not counted). */
export function progressOf(item, { groups }, level) {
  let done = 0
  let total = 0
  const walk = (parentId) => {
    for (const child of groups.get(parentId) || []) {
      if (child.level === level && child.state !== 'cancelled') {
        total += 1
        if (child.state === 'done') done += 1
      }
      walk(child.id)
    }
  }
  walk(item.id)
  return { done, total }
}

/**
 * What holds a row back: the rows it depends on that are not closed (with who holds each: the operator, a person or a tier), the books it waits for (named,
 * nothing of what they hold), while it is waiting, what it waits for, and why it is held back (`hold_reason`, which the backend gives only while it holds).
 * `nameOf` words whom it waits for (`whoText`), for a caller that writes that line.
 * @returns {({ kind: 'row', title: string, holder: ReturnType<typeof holderOf> } | { kind: 'book', book: string } | { kind: 'wait' | 'hold', text: string })[]}
 */
export function blockersOf(item, { byId, links, tierOf }, nameOf = (name) => name) {
  const held = []
  for (const link of links) {
    if (link.kind !== 'depends' || link.item_id !== item.id) continue
    const other = byId.get(link.other_id)
    if (other && !isClosed(other)) held.push({ kind: 'row', title: other.title, holder: holderOf(other, tierOf(other)) })
    else if (!other && link.external_db) held.push({ kind: 'book', book: link.external_db })
  }
  const waiting = item.state === 'waiting' ? [item.wait_condition, nameOf(item.waiting_on)].filter(Boolean).join(' / ') : ''
  if (waiting) held.push({ kind: 'wait', text: waiting })
  if (item.hold_reason) held.push({ kind: 'hold', text: item.hold_reason })
  return held
}
