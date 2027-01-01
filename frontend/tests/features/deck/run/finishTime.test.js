import { describe, it, expect } from 'vitest'
import { runningPlan } from '../../../../src/features/deck/run/runningPlan.js'
import { indexRows } from '../../../../src/features/deck/run/runRows.js'
import { book, changed, RUN_LINKS, started } from './runBoard.js'
import table from './finishTimeCases.json'

const NOW = Date.parse('2026-12-12T12:00:00+09:00')
const at = (clock) => `2026-12-12T${clock}:00+09:00`
const HOUR = 3_600_000

const finish = (changes, links = RUN_LINKS) => runningPlan(indexRows([book(changed(changes), links)]), NOW).finish
const hoursFromNow = (result) => (result.at - NOW) / HOUR
const run = (item = {}, extra = {}) => ({ run: started(extra), ...item })
const doneAt = (clock) => run({ state: 'done', done_at: at(clock) })

describe('when the started rows will be done', () => {
  it('takes the longest chain along the dependencies, less the time a row has been worked on', () => {
    // 101 (1.5 h, an hour in) → 102 (2 h) → 103 (1 h); 201 (1 h) beside them
    const result = finish({ 101: run({ state: 'doing', state_at: at('11:00') }), 102: run(), 103: run(), 201: run() })
    expect(hoursFromNow(result)).toBe(3.5)
  })

  it('takes a row worked on for longer than its estimate as no time left', () => {
    const result = finish({ 101: run({ state: 'doing', state_at: at('08:00') }), 102: run() })
    expect(hoursFromNow(result)).toBe(2)
  })

  it('takes the pace of the last three hours when it is the later one', () => {
    // one row done in three hours and two left: six hours, longer than the chain of 1.5 h
    const result = finish({ 101: run(), 201: run(), 203: doneAt('11:00') })
    expect(hoursFromNow(result)).toBe(6)
  })

  it('counts the pace of a run younger than three hours from its start', () => {
    // started 09:00 + 2 h = 11:00: one row done in that hour, two left
    const late = { at: at('11:00') }
    const result = finish({ 101: run({}, late), 201: run({}, late), 202: run({ state: 'done', done_at: at('11:30') }, late) })
    expect(hoursFromNow(result)).toBe(2)
  })

  it('does not start a row before the time it waits for', () => {
    const result = finish({ 101: run({ state: 'waiting', wait_until: at('17:00') }), 102: run() })
    expect(hoursFromNow(result)).toBe(5 + 1.5 + 2)
  })

  it('leaves out a row that waits for the operator or is stuck, and every row behind one', () => {
    // 111 is the operator's and 112 waits for it; 201 is stuck; 205 is counted
    const result = finish({ 111: run(), 112: run(), 201: run({}, { stuck: true }), 205: run(), 203: doneAt('11:00') })
    expect(result.leftOut).toBe(3)
    expect(hoursFromNow(result)).toBe(3)
  })

  it('leaves out a row behind a question of a row that is not running', () => {
    const result = finish({ 101: { state: 'waiting', waiting_on: 'operator' }, 102: run(), 103: run() })
    expect(result).toEqual({ at: null, leftOut: 2, unestimated: 0 })
  })

  it('gives no time when there is no estimate and nothing was done, and counts the rows without one', () => {
    expect(finish({ 202: run() })).toEqual({ at: null, leftOut: 0, unestimated: 1 })
  })

  it('says nothing of a time when no row is open', () => {
    expect(finish({ 101: doneAt('11:00') })).toBeNull()
  })
})

// The backend works out the same time (`backend/deck/rules/finish_time.py`) and is tried on the same table.
describe('the table of cases the backend shares', () => {
  const now = Date.parse(table.now)

  it.each(table.cases)('$name', ({ books, expect: expected }) => {
    const result = runningPlan(indexRows(books), now).finish
    const read = result && { hours: result.at === null ? null : (result.at - now) / HOUR, leftOut: result.leftOut, unestimated: result.unestimated }
    expect(read).toEqual(expected)
  })
})
