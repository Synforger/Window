import { describe, it, expect } from 'vitest'
import { runningPlan } from '../../../../src/features/deck/run/runningPlan.js'
import { indexRows } from '../../../../src/features/deck/run/runRows.js'
import { book, changed, key, RUN_ITEMS, RUN_LINKS, started } from './runBoard.js'

const plan = (changes, links = RUN_LINKS) => runningPlan(indexRows([book(changed(changes), links)]))
const statusOf = (result, id) => result.cards.get(key(id)).status
const run = (extra = {}, item = {}) => ({ run: started(extra), ...item })

describe('how the started rows stand', () => {
  it('is empty while nothing was started', () => {
    expect(plan({}).counts.total).toBe(0)
  })

  it('says done, working, waiting for the work before, the operator and stuck', () => {
    const result = plan({
      101: run({ done_event_id: 7 }, { state: 'done' }),
      102: run({}, { state: 'doing' }),
      103: run(),
      111: run(),
      112: run(),
      201: run({ stuck: true }),
      202: run({}, { state: 'waiting' }),
      205: run(),
    })
    expect([101, 102, 103, 111, 112, 201, 202, 205].map((id) => statusOf(result, id))).toEqual(['done', 'doing', 'later', 'ask', 'later', 'stuck', 'ready', 'ready'])
    expect(result.counts).toEqual({ total: 8, done: 1, doing: 1, asks: 1, stuck: 1 })
  })

  it('says a question of a row as the operator’s turn even while something before it is open', () => {
    expect(statusOf(plan({ 103: run({}, { state: 'waiting', waiting_on: 'operator', needs_human: false }) }), 103)).toBe('ask')
  })

  it('names the row that holds a stuck one back, and none for a row stuck by itself', () => {
    const result = plan({ 101: run({}, { state: 'waiting' }), 102: run({ stuck: true, blocker: 101 }), 103: run({ stuck: true, blocker: 9999 }), 205: run({ stuck: true }) })
    expect([102, 103, 205].map((id) => result.cards.get(key(id)).heldUp)).toEqual([{ title: 'Write the dependencies' }, { title: null }, null])
  })

  it('takes a waiting row whose needs are all done as one that can go', () => {
    const result = plan({ 101: run({}, { state: 'done' }), 102: run({}, { state: 'waiting' }), 205: run({ stuck: true }, { state: 'waiting' }) })
    expect([statusOf(result, 102), statusOf(result, 205)]).toEqual(['ready', 'stuck'])
  })

  it('joins a row started later to the rail of what it waits for, and shows a row that does not run as stopping there', () => {
    const first = plan({ 101: run(), 103: run() })
    expect(first.cards.get(key(102)).kind).toBe('unpicked')
    const both = plan({ 101: run(), 102: run(), 103: run() })
    expect(both.lanes).toHaveLength(1)
    expect(both.lanes[0].members).toEqual([101, 102, 103].map(key))
  })

  it('sets apart a rail whose rows are all done, and each row joined to nothing goes there by itself', () => {
    const done = { state: 'done' }
    const result = plan({ 101: run({}, done), 102: run({}, done), 201: run({}, done), 205: run() })
    expect(result.finished.map((lane) => lane.members)).toEqual([[key(101), key(102)], [key(201)]])
    expect(result.lanes.map((lane) => [lane.solo, lane.members])).toEqual([[true, [key(205)]]])
  })

  it('leaves out what was looked at and what was cancelled', () => {
    const result = plan({ 101: run({ seen: true }, { state: 'done' }), 102: run(), 201: run({}, { state: 'cancelled' }) })
    expect(result.counts.total).toBe(1)
    expect(statusOf(result, 102)).toBe('ready')
  })

  it('adds the estimates and what was spent account by account, from the first start', () => {
    const result = plan({
      101: { ...run({ at: '2026-12-12T10:00:00+09:00' }, { state: 'done' }), actual_head_pct: 0.4, actual_children_pct: 0.1 },
      201: run({ at: '2026-12-12T09:30:00+09:00' }),
    })
    expect(result.planned.map((entry) => entry.account)).toEqual(['company', 'personal'])
    expect(result.spent).toEqual([{ account: 'personal', pct: 0.5 }])
    expect(result.since).toBe('2026-12-12T09:30:00+09:00')
  })
})
