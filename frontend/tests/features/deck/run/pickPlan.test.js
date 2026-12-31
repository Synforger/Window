import { describe, it, expect } from 'vitest'
import { pickPlan } from '../../../../src/features/deck/run/pickPlan.js'
import { orderByNeeds, railsOf } from '../../../../src/features/deck/run/railLayout.js'
import { indexRows, startedAs } from '../../../../src/features/deck/run/runRows.js'
import { targetsOfHeading, targetsOfRow } from '../../../../src/features/deck/run/runTargets.js'
import { book, changed, key, RUN_ITEMS, RUN_LINKS, started } from './runBoard.js'

const plan = (ids, items = RUN_ITEMS, links = RUN_LINKS) => pickPlan(indexRows([book(items, links)]), ids.map(key))
const depends = (itemId, otherId, extra = {}) => ({ id: itemId * 1000 + (otherId ?? 1), kind: 'depends', item_id: itemId, other_id: otherId, external_db: null, ...extra })
const columnsOf = (rail) => Object.fromEntries(rail.keys.map((at) => [at.split(':')[1], rail.columns.get(at)]))
const toneOf = (result, id) => {
  const card = result.cards.get(key(id))
  return { kind: card.kind, stopped: card.stopped, looped: card.looped }
}

describe('the order of the rows of a rail', () => {
  it('puts a row right of the last of the rows it waits for, and marks a circle and what is behind it', () => {
    const needs = { a: [], b: ['a'], c: ['a', 'b'], x: ['y'], y: ['x'], z: ['y'] }
    const { columns, looped } = orderByNeeds(Object.keys(needs), (name) => needs[name])
    expect(['a', 'b', 'c'].map((name) => columns.get(name))).toEqual([0, 1, 2])
    expect([...looped].sort()).toEqual(['x', 'y', 'z'])
    expect([...columns.keys()].sort()).toEqual(['a', 'b', 'c', 'x', 'y', 'z'])
  })

  it('never draws the way back of a circle, and keeps the cards of one column on lines of their own', () => {
    const needs = { a: ['b'], b: ['a'], c: [], d: [], e: ['c', 'd'] }
    const { rails } = railsOf(Object.keys(needs), (name) => needs[name])
    expect(rails[0].edges).toEqual([['a', 'b']])
    expect(rails[1].lines.get('c')).not.toBe(rails[1].lines.get('d'))
    expect(rails[1].lineCount).toBe(2)
  })
})

describe('the plan of the picked rows', () => {
  it('makes one rail of the rows joined by dependency, a row with two prerequisites after both, and one group of the rest', () => {
    const result = plan([101, 102, 103, 111, 112, 201, 202])
    expect(result.rails).toHaveLength(1)
    expect(columnsOf(result.rails[0])).toEqual({ 101: 0, 102: 1, 103: 2, 111: 0, 112: 2 })
    expect(result.alone).toEqual([key(201), key(202)])
  })

  it('takes the time from the longest chain, the tokens account by account, and counts apart what it cannot add', () => {
    const { summary } = plan([101, 102, 103, 111, 112, 201, 202])
    expect(summary).toMatchObject({ count: 7, immediate: 3, hours: 4.5, asks: 1, blocked: 0, looped: 0, unestimated: 1 })
    expect(summary.tokens.map(({ account, pct }) => [account, Number(pct.toFixed(2))])).toEqual([['company', 0.2], ['personal', 1.6]])
  })

  it('keeps the share of a row that names no account apart', () => {
    const { summary } = plan([101, 201], changed({ 101: { accounts: undefined } }))
    expect(summary.tokens.map((entry) => entry.account)).toEqual(['company', null])
  })

  it('draws a prerequisite that is not picked as a dashed card, and leaves what is behind it out of the time and the tokens', () => {
    const result = plan([101, 103, 111, 112])
    expect(toneOf(result, 102)).toMatchObject({ kind: 'unpicked', stopped: true })
    expect(toneOf(result, 103)).toMatchObject({ stopped: true })
    expect(toneOf(result, 112)).toMatchObject({ stopped: true })
    expect(result.summary).toMatchObject({ count: 4, blocked: 2, hours: 1.5 })
    expect(result.summary.tokens[0].pct).toBeCloseTo(0.6)
  })

  it('takes a prerequisite from another theme like any other', () => {
    const links = [...RUN_LINKS, depends(201, 101)]
    const together = plan([101, 201], RUN_ITEMS, links)
    expect(columnsOf(together.rails[0])).toEqual({ 101: 0, 201: 1 })
    expect(together.summary.hours).toBe(2.5)
    const alone = plan([201], RUN_ITEMS, links)
    expect(toneOf(alone, 101).kind).toBe('unpicked')
    expect(alone.summary).toMatchObject({ blocked: 1, immediate: 0, hours: 0 })
  })

  it('waits for nothing behind a cancelled or a done prerequisite', () => {
    expect(plan([205]).summary).toMatchObject({ immediate: 1, blocked: 0, hours: 0.5 })
    expect(plan([102], changed({ 101: { state: 'done' } })).summary).toMatchObject({ immediate: 1, blocked: 0 })
  })

  it('lets a prerequisite that is being done or runs already stand without stopping anything', () => {
    const doing = plan([102], changed({ 101: { state: 'doing' } }))
    expect(toneOf(doing, 101)).toMatchObject({ kind: 'going', stopped: false })
    expect(doing.summary).toMatchObject({ immediate: 0, blocked: 0, hours: 2 })
    expect(toneOf(plan([102], changed({ 101: { run: started() } })), 101).kind).toBe('going')
  })

  it('stops behind a row that cannot be picked and behind another book', () => {
    expect(toneOf(plan([102], changed({ 101: { level: 'project' } })), 101)).toMatchObject({ kind: 'unpickable', stopped: true })
    const outside = plan([101], RUN_ITEMS, [depends(101, null, { external_db: 'company' })])
    expect(outside.cards.get('personal>company')).toMatchObject({ kind: 'elsewhere', stopped: true })
    expect(outside.summary.blocked).toBe(1)
  })

  it('counts rows that wait for each other as rows that will not start', () => {
    const { summary } = plan([101, 102], RUN_ITEMS, [depends(101, 102), depends(102, 101)])
    expect(summary).toMatchObject({ looped: 2, blocked: 0, hours: 0, immediate: 0, tokens: [] })
  })

  it('starts at once a waiting row that needs no other row', () => {
    const { summary } = plan([101, 201], changed({ 201: { state: 'waiting' } }))
    expect(summary).toMatchObject({ immediate: 2 })
  })

  it('picks a started row only once the backend says nobody has it in hand', () => {
    const stuck = { run: started({ stuck: true }), in_hand: false }
    const items = changed({ 101: stuck, 201: { state: 'doing', in_hand: false }, 203: { state: 'doing', in_hand: true }, 205: { run: started(), in_hand: true } })
    expect(plan([101, 201, 203, 205], items).picked).toEqual([key(101), key(201)])
    expect([101, 201, 203, 205].map((id) => startedAs(items.find((item) => item.id === id)))).toEqual([null, null, 'doing', 'run'])
  })

  it('counts a row set to someday and a provisional one as rows that can be picked', () => {
    const items = changed({ 101: { state: 'someday' }, 102: { state: 'provisional' } })
    expect(toneOf(plan([102], items), 101)).toMatchObject({ kind: 'unpicked', stopped: true })
    const both = plan([101, 102], items)
    expect(both.picked).toEqual([key(101), key(102)])
    expect(both.summary).toMatchObject({ count: 2, immediate: 1, blocked: 0, hours: 3.5 })
  })

  it('drops a ticked row that can no longer be picked', () => {
    expect(plan([101, 203, 204]).picked).toEqual([key(101)])
  })
})

describe('what a box of the table stands for', () => {
  const lineOf = (id) => ({ type: 'line', row: { kind: 'task', item: RUN_ITEMS.find((item) => item.id === id) } })

  it('takes the tasks that can be picked, of a line, of a row of another kind and of every heading below', () => {
    expect(targetsOfRow(lineOf(101).row)).toEqual([key(101)])
    expect(targetsOfRow(lineOf(203).row)).toEqual([])
    expect(targetsOfRow({ kind: 'project', item: RUN_ITEMS[2], tasks: RUN_ITEMS.filter((item) => item.parent_id === 10) })).toEqual([101, 102, 103].map(key))
    const heading = { type: 'heading', nodes: [{ type: 'heading', nodes: [lineOf(101), lineOf(203)] }, lineOf(101), lineOf(102)] }
    expect(targetsOfHeading(heading)).toEqual([101, 102].map(key))
  })
})
