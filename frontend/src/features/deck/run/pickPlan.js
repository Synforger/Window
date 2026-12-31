// What the panel under the table says of the picked rows: the rails they make (with the rows they wait for that are not picked, drawn as dashed cards),
// and the figures of the head. A row behind a prerequisite that will not start is left out of the time and the tokens, and so is a row with no estimate:
// each is counted in a number of its own, never mixed into a sum. Pure. Used by `RunPanel.jsx`.

import { railsOf } from './railLayout.js'
import { asksOperator, hasHours, isEstimated, isOperatorRow, isOutsideWait, isPickable, openNeeds } from './runRows.js'
import { estimatedByAccount, leftByAccount } from './tokenSums.js'

const PICKED = 'picked'

/**
 * How a card stands that is not picked: `unpicked` (it can be picked), `going` (it is being done or runs already, so what waits for it will start),
 * `unpickable` (anything that will not start by this, as a row that is not a task), `elsewhere` (a book only named).
 */
function ghostKind(need) {
  if (!need.item) return 'elsewhere'
  if (need.item.state === 'doing' || need.item.run) return 'going'
  return isPickable(need.item) ? 'unpicked' : 'unpickable'
}

/**
 * @param {Map<string, import('./runRows.js').RunRow>} index every row (`indexRows`)
 * @param {string[]} pickedKeys what the operator ticked; a row that can no longer be picked is dropped
 */
export function pickPlan(index, pickedKeys) {
  const picked = pickedKeys.filter((key) => index.has(key) && isPickable(index.get(key).item))
  const isPicked = new Set(picked)
  const cards = new Map(picked.map((key) => [key, { key, kind: PICKED, row: index.get(key), need: null }]))
  const needs = new Map()
  for (const key of picked) {
    const list = openNeeds(index.get(key))
    needs.set(key, list.map((need) => need.key))
    for (const need of list) {
      if (!cards.has(need.key)) cards.set(need.key, { key: need.key, kind: ghostKind(need), row: index.get(need.key) ?? null, need })
    }
  }
  const needsOf = (key) => needs.get(key) ?? []
  // in the order the books hold the rows, a card that is only waited for beside the row that waits for it
  const keys = [...cards.keys()]
  const { rails, alone, looped, order } = railsOf(keys, needsOf)

  const stopped = new Set()
  const ends = new Map()
  for (const key of order) {
    const card = cards.get(key)
    const before = needsOf(key)
    const isStopped = card.kind === PICKED ? looped.has(key) || before.some((need) => stopped.has(need)) : card.kind !== 'going'
    if (isStopped) stopped.add(key)
    const hours = card.kind === PICKED && !isStopped && hasHours(card.row.item) && isEstimated(card.row.item) ? card.row.item.estimate_hours : 0
    ends.set(key, Math.max(0, ...before.map((need) => ends.get(need) ?? 0)) + hours)
  }
  for (const card of cards.values()) {
    card.stopped = stopped.has(card.key)
    card.looped = card.kind === PICKED && looped.has(card.key)
    card.outside = card.kind === PICKED && isOutsideWait(card.row)
    card.atOnce = card.kind === PICKED && !card.stopped && !card.outside && needsOf(card.key).length === 0 && !asksOperator(card.row.item)
  }

  const mine = picked.map((key) => cards.get(key))
  const counted = mine.filter((card) => !card.stopped && isEstimated(card.row.item))
  const withHours = rails.map((rail) => ({
    ...rail,
    hours: Math.max(...rail.keys.map((key) => ends.get(key))),
    picked: rail.keys.filter((key) => isPicked.has(key)),
    allStopped: rail.keys.filter((key) => isPicked.has(key)).every((key) => stopped.has(key)),
  }))
  return {
    picked,
    cards,
    rails: [...withHours].sort((a, b) => b.hours - a.hours),
    alone,
    summary: {
      count: picked.length,
      immediate: mine.filter((card) => card.atOnce).length,
      hours: Math.max(0, ...picked.map((key) => ends.get(key))),
      tokens: estimatedByAccount(counted.map((card) => card.row.item)),
      left: leftByAccount(counted.map((card) => card.row.item)),
      asks: mine.filter((card) => asksOperator(card.row.item)).length,
      outside: mine.filter((card) => card.outside).length,
      blocked: mine.filter((card) => card.stopped && !card.looped).length,
      looped: mine.filter((card) => card.looped).length,
      unestimated: mine.filter((card) => !isOperatorRow(card.row.item) && !isEstimated(card.row.item)).length,
    },
  }
}
