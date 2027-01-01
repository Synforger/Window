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
      101: run({ done_event_id: 7 }, { state: 'done', done_at: '2026-12-12T10:00:00+09:00' }),
      102: run({}, { state: 'doing' }),
      103: run(),
      111: run(),
      112: run(),
      201: run({ stuck: true }),
      202: run({}, { state: 'waiting' }),
      205: run(),
    })
    expect([101, 102, 103, 111, 112, 201, 202, 205].map((id) => statusOf(result, id))).toEqual(['done', 'doing', 'later', 'ask', 'later', 'stuck', 'ready', 'ready'])
    expect(result.counts).toEqual({ total: 8, done: 1, left: 7, doing: 1, asks: 1, stuck: 1 })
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

  it('puts what is stuck first, then the operator’s turn, then the rest, among the rows joined to nothing too', () => {
    const question = { state: 'waiting', waiting_on: 'operator' }
    const railOfStuck = { 101: run({ stuck: true }), 102: run(), 103: run() }
    const alone = { 201: run({}, { state: 'doing' }), 202: run({}, question), 205: run({ stuck: true }) }
    expect(plan(alone).lanes.map((lane) => lane.members)).toEqual([205, 202, 201].map((id) => [key(id)]))
    const members = plan({ ...railOfStuck, ...alone }).lanes.map((lane) => lane.members)
    expect(members).toEqual([[101, 102, 103], [205], [202], [201]].map((ids) => ids.map(key)))
    // a rail with nothing to look at stands below a row at the operator's turn
    const calm = plan({ 101: run({}, { state: 'doing' }), 102: run(), 103: run(), 202: run({}, question) })
    expect(calm.lanes.map((lane) => lane.members)).toEqual([[202], [101, 102, 103]].map((ids) => ids.map(key)))
  })

  it('names the row that starts at a time on each card that waits for it, the last to start of several, and none on a card that waits for no such row', () => {
    const [soon, late] = ['2026-12-13T01:00:00+00:00', '2026-12-13T03:00:00+00:00']
    const result = plan({ 101: run({}, { state: 'waiting', wait_until: soon }), 102: run(), 103: run(), 111: run({}, { state: 'waiting', wait_until: late }), 112: run() })
    expect([101, 102, 103, 112].map((id) => result.cards.get(key(id)).startAhead)).toEqual([
      null, { title: 'Write the dependencies', at: soon }, { title: 'Write the dependencies', at: soon }, { title: 'Decide the order of questions', at: late }])
    expect(plan({ 101: run({}, { state: 'doing' }), 102: run() }).cards.get(key(102)).startAhead).toBeNull()
  })

  it('sets apart a rail whose rows are all done, and each row joined to nothing goes there by itself', () => {
    const done = { state: 'done' }
    const result = plan({ 101: run({}, done), 102: run({}, done), 201: run({}, done), 205: run() })
    expect(result.finished.map((lane) => lane.members)).toEqual([[key(101), key(102)], [key(201)]])
    expect(result.lanes.map((lane) => [lane.solo, lane.members])).toEqual([[true, [key(205)]]])
  })

  it('keeps counting a done row as done after it is looked at, though its card leaves', () => {
    const done = { state: 'done', done_at: '2026-12-12T10:00:00+09:00' }
    const before = plan({ 101: run({}, done), 102: run() })
    const after = plan({ 101: run({ seen: true }, done), 102: run() })
    expect([before.counts.done, before.counts.total]).toEqual([1, 2])
    expect([after.counts.done, after.counts.total]).toEqual([1, 2])
    expect(after.cards.has(key(101))).toBe(false)
  })

  it('does not begin the count anew when a row is added later', () => {
    const done = { state: 'done', done_at: '2026-12-12T10:00:00+09:00' }
    const later = { at: '2026-12-12T11:00:00+09:00' }
    const result = plan({ 101: run({}, done), 102: run(), 103: run(), 205: run(later) })
    expect([result.counts.done, result.counts.total, result.counts.left]).toEqual([1, 4, 3])
  })

  it('leaves what was done before the run began out of the count', () => {
    const early = { state: 'done', done_at: '2026-12-12T08:00:00+09:00' }
    const result = plan({ 101: run({}, early), 102: run() })
    expect([result.counts.done, result.counts.total]).toEqual([0, 1])
  })

  it('counts only the done rows not looked at once no row is open', () => {
    const done = { state: 'done', done_at: '2026-12-12T10:00:00+09:00' }
    const result = plan({ 101: run({ seen: true }, done), 102: run({}, done) })
    expect([result.counts.done, result.counts.total, result.counts.left]).toEqual([1, 1, 0])
    expect(plan({ 101: run({ seen: true }, done) }).counts.total).toBe(0)
  })

  it('dates the run by the middle of the starts, as in a book where most rows were started together', () => {
    // 121 open rows, 106 of them started in the hour after 23:00 and the others after it; 74 rows done since 23:28
    const clock = (day, time) => `2026-12-${day}T${time}:00+09:00`
    const rows = (count, from, made) => Array.from({ length: count }, (_, n) => ({ ...RUN_ITEMS.at(-1), id: from + n, ...made(n) }))
    const open = [
      ...rows(106, 1000, () => ({ run: started({ at: clock('31', '23:28') }) })),
      ...rows(15, 2000, () => ({ run: started({ at: '2027-01-01T01:30:00+09:00' }) })),
    ]
    const done = rows(74, 3000, (n) => ({ state: 'done', done_at: `2027-01-01T00:${String(n % 60).padStart(2, '0')}:00+09:00`, run: started({ at: clock('31', '23:28'), seen: n < 60 }) }))
    const before = rows(5, 4000, () => ({ state: 'done', done_at: clock('31', '22:00'), run: started({ at: clock('31', '21:00') }) }))
    const result = runningPlan(indexRows([book([...open, ...done, ...before], [])]))
    expect([result.counts.done, result.counts.total, result.counts.left]).toEqual([74, 195, 121])
  })

  it('leaves out what was looked at and what was cancelled', () => {
    const result = plan({ 101: run({ seen: true }, { state: 'done', done_at: '2026-12-12T08:00:00+09:00' }), 102: run(), 201: run({}, { state: 'cancelled' }) })
    expect(result.counts.total).toBe(1)
    expect(statusOf(result, 102)).toBe('ready')
  })

  it('adds the estimates and what was spent account by account', () => {
    const result = plan({
      101: { ...run({ at: '2026-12-12T10:00:00+09:00' }, { state: 'done', done_at: '2026-12-12T11:00:00+09:00' }), actual_head_pct: 0.4, actual_children_pct: 0.1 },
      201: run({ at: '2026-12-12T09:30:00+09:00' }),
    })
    expect(result.planned.map((entry) => entry.account)).toEqual(['company', 'personal'])
    expect(result.spent).toEqual([{ account: 'personal', pct: 0.5 }])
  })

  it('adds into the estimate and the spent the done rows it counts, looked at or not', () => {
    const done = { state: 'done', done_at: '2026-12-12T10:00:00+09:00', actual_head_pct: 0.4, actual_children_pct: 0.1 }
    const result = plan({ 101: { ...run({ seen: true }, done) }, 201: run() })
    expect(result.spent).toEqual([{ account: 'personal', pct: 0.5 }])
    expect(result.planned.map((entry) => entry.account)).toEqual(['company', 'personal'])
  })
})
