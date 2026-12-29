// The order of dependencies among the rows of one heading (dependsOrder.js): a row stands under what it waits for, whatever the days say.
import { describe, it, expect } from 'vitest'
import { byDueDay, dependsOrder } from '../../../src/features/deck/dependsOrder.js'
import { row } from './sampleBoard.js'

const task = (id, due, extra = {}) => row(id, 'task', 2, id, `t${id}`, { due, ...extra })
const waits = (id, otherId, extra = {}) => ({ kind: 'depends', item_id: id, other_id: otherId, ...extra })
const order = (rows, links) => dependsOrder(rows, links).map((item) => item.id)
const day = (date) => `2026-12-${date}`

/** How many rows stand above a row they wait for, among the rows that are open. */
function above(ordered, links) {
  const at = new Map(ordered.map((id, place) => [id, place]))
  return links.filter((link) => at.has(link.item_id) && at.has(link.other_id) && at.get(link.item_id) < at.get(link.other_id)).length
}

describe('the order of dependencies', () => {
  it('stands the rows that wait for nothing by their due day, the deadline before the due day, the ones with no day last', () => {
    expect(order([task(1, null), task(2, day(20)), task(3, day(25), { deadline: day(15) })], [])).toEqual([3, 2, 1])
  })

  it('puts a waiting row right under the row it waits for, however near its own day is', () => {
    const links = [waits(1, 3), waits(4, 1)]
    const ordered = order([task(1, day(11)), task(2, day(20)), task(3, day(25)), task(4, day(12))], links)
    expect(ordered).toEqual([2, 3, 1, 4])
    expect(above(ordered, links)).toBe(0)
  })

  it('puts a row that waits for several under the lowest of them', () => {
    const links = [waits(1, 2), waits(1, 3)]
    expect(order([task(1, day(11)), task(2, day(13)), task(3, day(20)), task(4, day(25))], links)).toEqual([2, 3, 1, 4])
  })

  it('keeps the tree of what waits together: what waits for a waiting row comes before the next row that waits for the first', () => {
    const links = [waits(2, 1), waits(3, 1), waits(4, 2)]
    expect(order([task(1, day(11)), task(2, day(12)), task(3, day(13)), task(4, day(14))], links)).toEqual([1, 2, 4, 3])
  })

  it('does not count what stands under another heading, that is what is not among the rows given', () => {
    expect(order([task(1, day(11)), task(2, day(20))], [waits(1, 99)])).toEqual([1, 2])
  })

  it('does not count a row that is cancelled or done: nothing waits for it any more, and a closed row waits for nothing', () => {
    for (const state of ['cancelled', 'done']) {
      expect(order([task(1, day(11)), task(2, day(20), { state })], [waits(1, 2)])).toEqual([1, 2])
      expect(order([task(1, day(11), { state }), task(2, day(20))], [waits(1, 2)])).toEqual([1, 2])
    }
  })

  it('stands the rows of a ring together by their due day, under what the ring waits for and over what waits for it', () => {
    // 3 and 4 wait for each other, 4 also for 2; 1 waits for 3
    const links = [waits(3, 4), waits(4, 3), waits(4, 2), waits(1, 3)]
    expect(order([task(1, day(11)), task(2, day(30)), task(3, day(15)), task(4, day(16)), task(5, day(31))], links)).toEqual([2, 3, 4, 1, 5])
  })

  it('ends for rows that only wait for each other, and leaves a row that names itself where its day puts it', () => {
    expect(order([task(1, day(12)), task(2, day(11))], [waits(1, 2), waits(2, 1)])).toEqual([2, 1])
    expect(order([task(1, day(11)), task(2, day(12))], [waits(1, 1)])).toEqual([1, 2])
  })

  it('leaves no waiting row above what it waits for, over many rows that wait across each other', () => {
    const rows = Array.from({ length: 40 }, (_, at) => task(at + 1, day(10 + ((at * 7) % 20))))
    const links = rows.flatMap((item) => [item.id * 3, item.id + 11].filter((other) => other <= 40).map((other) => waits(other, item.id)))
    const ordered = order(rows, links)
    expect(ordered).toHaveLength(40)
    expect(above(ordered, links)).toBe(0)
  })

  it('reads a line by its book when it names one, so rows of one number in two books stay apart', () => {
    const rows = [task(1, day(11)), task(2, day(20)), task(1, day(12), { book: 'company', title: 'there' })]
    expect(dependsOrder(rows, [waits(1, 2, { book: 'personal' })]).map((item) => item.title)).toEqual(['there', 't2', 't1'])
  })

  it('orders the rows of a table by the row each holds, in the order given for the rows that do not wait', () => {
    const rows = [task(1, day(11)), task(2, day(20)), task(3, day(30))].map((item) => ({ item }))
    const latestFirst = (a, b) => byDueDay(b, a)
    expect(dependsOrder(rows, [waits(3, 1)], latestFirst).map((one) => one.item.id)).toEqual([2, 1, 3])
    expect(rows.map((one) => one.item.id)).toEqual([1, 2, 3])
  })
})
