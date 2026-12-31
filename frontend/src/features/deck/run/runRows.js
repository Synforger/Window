// The rows of the books as running reads them: each with its holder, the PJ it stands in and what it waits for (the `depends` lines), and the few things
// asked of one row (can it be picked, does it wait for the operator, is it estimated). No screen, no request. Used by the other files of this folder.

import { rowKey } from '../boardData.js'
import { holderOf } from '../holderLabel.js'
import { tierResolver } from '../tierId.js'

const OPERATOR = 'operator'
const PICKABLE_STATES = new Set(['todo', 'waiting', 'someday', 'provisional'])

/**
 * @typedef {{ key: string, item: object | null, book: string | null }} Need what a row waits for: a row of its own book (`item`), or a book it only names (`book`)
 * @typedef {{ key: string, item: object, holder: ReturnType<typeof holderOf>, project: string, needs: Need[] }} RunRow
 */

export const isSettled = (item) => item.state === 'done' || item.state === 'cancelled'

/** Whether a row can be picked to run: a task of this machine that has not started and is not running already. */
export const isPickable = (item) => item.level === 'task' && PICKABLE_STATES.has(item.state) && !item.run && !item.machine

/**
 * What a task that was started shows in the place of its box: `run` (it was started by running), `doing` (it is being worked on), null for every other row
 * (one that can be picked, one that is done or cancelled, and a row of another kind or machine).
 */
export function startedAs(item) {
  if (item.level !== 'task' || item.machine || isSettled(item)) return null
  if (item.run) return 'run'
  return item.state === 'doing' ? 'doing' : null
}

/** Whether an open row waits on the operator, as a task whose question is not answered does (the same reading as the backend's `rules/run_state.py`). */
export const hasQuestion = (item) => !isSettled(item) && (item.waiting_on ?? '').trim().toLowerCase() === OPERATOR

/** Whether an open row moves only when the operator does: it is theirs, or it asks them. */
export const asksOperator = (item) => !isSettled(item) && (item.assignee === OPERATOR || hasQuestion(item))

export const isOperatorRow = (item) => item.assignee === OPERATOR

const isGiven = (value) => value !== null && value !== undefined

export const hasHours = (item) => isGiven(item.estimate_hours)

/** Whether a row holds both estimates running adds up: the hours, and a share of a window for the head or the children. */
export const isEstimated = (item) => hasHours(item) && (isGiven(item.estimate_head_pct) || isGiven(item.estimate_children_pct))

/** The title of the nearest PJ above a row, empty when it stands in none. */
function projectOf(item, byId) {
  const seen = new Set()
  for (let row = byId.get(item.parent_id); row && !seen.has(row.id); row = byId.get(row.parent_id)) {
    if (row.level === 'project') return row.title
    seen.add(row.id)
  }
  return ''
}

/**
 * Every row of the books, by its key (`book:id`).
 * @param {{ name: string, items: object[], links?: object[] }[]} books
 * @returns {Map<string, RunRow>}
 */
export function indexRows(books) {
  const index = new Map()
  for (const book of books) {
    const byId = new Map(book.items.map((item) => [item.id, item]))
    const tierOf = tierResolver(book.items)
    const needs = new Map()
    for (const link of book.links ?? []) {
      if (link.kind !== 'depends') continue
      const other = byId.get(link.other_id)
      const need = other
        ? { key: rowKey(other), item: other, book: null }
        : link.external_db ? { key: `${book.name}>${link.external_db}`, item: null, book: link.external_db } : null
      if (need) needs.set(link.item_id, [...(needs.get(link.item_id) ?? []), need])
    }
    for (const item of book.items) {
      index.set(rowKey(item), { key: rowKey(item), item, holder: holderOf(item, tierOf(item)), project: projectOf(item, byId), needs: needs.get(item.id) ?? [] })
    }
  }
  return index
}

/** What a row still waits for: a row that is done or cancelled holds nothing back, a book only named is waited for as long as it is named. */
export const openNeeds = (row) => row.needs.filter((need) => !need.item || !isSettled(need.item))

/** Whether a row waits for a person or something outside: it waits, it needs no row (one whose needs are all done may start) and it is not the operator's turn. A start tells no tab about it. */
export const isOutsideWait = (row) => row.item.state === 'waiting' && row.needs.length === 0 && !asksOperator(row.item)
