// What "Running" shows: every row that was started and not looked at yet, in rails, each card with how it stands, the figures of the head, and the rails
// whose rows are all done set apart. All the runs are one: a row started later joins the rail of what it waits for. The rows that are joined to nothing
// make one rail together, and each goes down to the done ones by itself. Pure. Used by `RunView.jsx` and, for the numbers beside the name of the view, by `RunTab.jsx`.

import { rowKey } from '../boardData.js'
import { railsOf } from './railLayout.js'
import { asksOperator, hasQuestion, isEstimated, openNeeds } from './runRows.js'
import { estimatedByAccount, spentByAccount } from './tokenSums.js'

/** Whether a row belongs to "Running": started on this machine, not looked at, and not cancelled. */
export const isRunning = (item) => !!item.run && !item.run.seen && item.state !== 'cancelled' && !item.machine

/** How a started row stands: `done`, `stuck` (it could go and nobody moves it), `ask` (the operator's turn), `later` (something before it is not done), `doing`, else `ready` (its state is said as it is). */
function statusOf(row) {
  const { item } = row
  if (item.state === 'done') return 'done'
  if (item.run.stuck) return 'stuck'
  if (hasQuestion(item)) return 'ask'
  if (openNeeds(row).length > 0) return 'later'
  if (asksOperator(item)) return 'ask'
  return item.state === 'doing' ? 'doing' : 'ready'
}

/** The row that holds a stuck row back, when the backend says it is stuck for that (`run.blocker`): `{ title }`, the title null for a row not read. A row
 * whose tab cannot go on (`run.stop`) says that instead. */
function heldUpBy(index, { item }) {
  if (!item.run.stuck || !item.run.blocker || item.run.stop) return null
  return { title: index.get(rowKey({ book: item.book, id: item.run.blocker }))?.item.title ?? null }
}

/** @param {Map<string, import('./runRows.js').RunRow>} index every row (`indexRows`) */
export function runningPlan(index) {
  const members = [...index.values()].filter((row) => isRunning(row.item))
  const isMember = new Set(members.map((row) => row.key))
  const cards = new Map(members.map((row) => [row.key, { key: row.key, kind: 'run', status: statusOf(row), row, need: null, heldUp: heldUpBy(index, row) }]))
  const needs = new Map()
  for (const row of members) {
    // what runs too is drawn also when it is done, so that the line into the next row stays; what does not run shows only while it is waited for
    const list = [...row.needs.filter((need) => isMember.has(need.key)), ...openNeeds(row).filter((need) => !isMember.has(need.key))]
    needs.set(row.key, list.map((need) => need.key))
    for (const need of list) {
      if (!cards.has(need.key)) cards.set(need.key, { key: need.key, kind: need.item?.state === 'doing' ? 'going' : need.item ? 'unpicked' : 'elsewhere', row: index.get(need.key) ?? null, need })
    }
  }
  const { rails, alone } = railsOf([...cards.keys()], (key) => needs.get(key) ?? [])
  const laneOf = (rail, keys, solo) => {
    const mine = keys.filter((key) => isMember.has(key))
    return { id: keys.join('|'), rail, keys, members: mine, solo, done: mine.every((key) => cards.get(key).status === 'done') }
  }
  const isDone = (key) => cards.get(key).status === 'done'
  const together = [alone.filter((key) => !isDone(key)), alone.filter(isDone)].filter((keys) => keys.length > 0)
  const lanes = [...rails.map((rail) => laneOf(rail, rail.keys, false)), ...together.map((keys) => laneOf(null, keys, true))]
  const items = members.map((row) => row.item)
  const estimated = items.filter(isEstimated)
  const countOf = (status) => members.filter((row) => cards.get(row.key).status === status).length
  return {
    cards,
    lanes: lanes.filter((lane) => !lane.done),
    finished: lanes.filter((lane) => lane.done),
    counts: { total: members.length, done: countOf('done'), doing: countOf('doing'), asks: countOf('ask'), stuck: countOf('stuck') },
    planned: estimatedByAccount(estimated),
    spent: spentByAccount(items),
    since: items.map((item) => item.run.at).sort((a, b) => Date.parse(a) - Date.parse(b))[0] ?? null,
  }
}
