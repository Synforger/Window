// What "Running" shows: every row that was started and not looked at yet, in rails, each card with how it stands, the figures of the head (a row looked at is
// still counted as done there), and the rails whose rows are all done set apart. All the runs are one: a row started later joins the rail of what it waits
// for. The rows that are joined to nothing stand together, and each goes down to the done ones by itself. What is stuck stands first, then what is at the
// operator's turn, then the rest. Pure. Used by `RunView.jsx` and, for the
// numbers beside the name of the view, by `RunTabLabel.jsx`.

import { rowKey } from '../boardData.js'
import { finishTime } from './finishTime.js'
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

/** The row that starts by itself at a time (`wait_until`) and that `row` waits for, through any number of rows: `{ title, at }`, the last to start when there
 * are several, null when there is none. */
function startAhead(index, row) {
  const seen = new Set([row.key])
  const pending = [row]
  let found = null
  while (pending.length > 0) {
    for (const { key, item } of openNeeds(pending.pop())) {
      if (!item || seen.has(key)) continue
      seen.add(key)
      pending.push(index.get(key))
      if (item.state === 'waiting' && item.wait_until && (!found || Date.parse(item.wait_until) > Date.parse(found.at))) found = { title: item.title, at: item.wait_until }
    }
  }
  return found
}

// What needs eyes first comes first: the stuck rows, then the operator's turn, then the rest.
const FIRST_SHOWN = ['stuck', 'ask']

/** The place of a card or a rail by the most pressing of its `statuses`. */
function rankOf(statuses) {
  const at = FIRST_SHOWN.findIndex((status) => statuses.includes(status))
  return at < 0 ? FIRST_SHOWN.length : at
}

/** When the run began: the middle of the times its open rows were started (of two, the earlier), so that a row added later does not begin it anew. */
function startOf(open) {
  const times = open.map((row) => Date.parse(row.item.run.at)).sort((a, b) => a - b)
  return times[Math.floor((times.length - 1) / 2)]
}

/** The items done since `start`, looked at or not: what the head counts as done while rows are open. */
function doneSince(index, start) {
  return [...index.values()].map((row) => row.item).filter((item) => item.run && !item.machine && item.state === 'done' && Date.parse(item.done_at) >= start)
}

/**
 * @param {Map<string, import('./runRows.js').RunRow>} index every row (`indexRows`)
 * @param {number | null} [now] the time the expected end is counted from; left out, no end is worked out (`finish` is null, as it is with no open row)
 */
export function runningPlan(index, now = null) {
  const members = [...index.values()].filter((row) => isRunning(row.item))
  const isMember = new Set(members.map((row) => row.key))
  const cards = new Map(members.map((row) => {
    const status = statusOf(row)
    return [row.key, { key: row.key, kind: 'run', status, row, need: null, heldUp: heldUpBy(index, row), startAhead: status === 'later' ? startAhead(index, row) : null }]
  }))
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
    const statuses = mine.map((key) => cards.get(key).status)
    return { id: keys.join('|'), rail, keys, members: mine, solo, rank: rankOf(statuses), done: statuses.every((status) => status === 'done') }
  }
  const isDone = (key) => cards.get(key).status === 'done'
  // the rows joined to nothing make one rail for each place, so that a stuck one does not lift the others with it
  const openAlone = alone.filter((key) => !isDone(key))
  const places = [...FIRST_SHOWN.keys(), FIRST_SHOWN.length]
  const together = [...places.map((place) => openAlone.filter((key) => rankOf([cards.get(key).status]) === place)), alone.filter(isDone)].filter((keys) => keys.length > 0)
  const lanes = [...rails.map((rail) => laneOf(rail, rail.keys, false)), ...together.map((keys) => laneOf(null, keys, true))]
  const open = members.filter((row) => row.item.state !== 'done')
  const start = open.length > 0 ? startOf(open) : null
  // with no open row there is no run to date, and the done rows not looked at are what is shown
  const done = open.length > 0 ? doneSince(index, start) : members.map((row) => row.item)
  const items = [...done, ...open.map((row) => row.item)]
  const countOf = (status) => members.filter((row) => cards.get(row.key).status === status).length
  return {
    cards,
    lanes: lanes.filter((lane) => !lane.done).sort((a, b) => a.rank - b.rank),
    finished: lanes.filter((lane) => lane.done),
    counts: { total: items.length, done: done.length, left: open.length, doing: countOf('doing'), asks: countOf('ask'), stuck: countOf('stuck') },
    planned: estimatedByAccount(items.filter(isEstimated)),
    spent: spentByAccount(items),
    finish: now === null || open.length === 0 ? null : finishTime(index, { open, done, start, now }),
  }
}
