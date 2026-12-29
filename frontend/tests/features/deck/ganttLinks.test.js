import { describe, it, expect } from 'vitest'
import { ganttLinks } from '../../../src/features/deck/ganttLinks.js'
import { HEAD_WIDTH_PX, linkRoute } from '../../../src/features/deck/ganttRoute.js'
import { rangeOf } from '../../../src/features/deck/ganttRange.js'
import { ganttLines } from '../../../src/features/deck/ganttLines.js'
import { buildTable } from '../../../src/features/deck/table/tableRows.js'
import { TODAY, row } from './sampleBoard.js'

const range = rangeOf(TODAY, 'quarter')
const ITEMS = [
  row(1, 'project', null, 1, 'P'),
  row(2, 'task', 1, 1, 'first', { start_planned: '2026-12-08', due: '2026-12-14' }),
  row(3, 'task', 1, 2, 'then', { start_planned: '2026-12-15', due: '2026-12-20' }),
]
const dependsOn = (id, itemId, otherId, extra = {}) => ({ id, kind: 'depends', item_id: itemId, other_id: otherId, external_db: null, ...extra })

const FLAGS = { closedMode: 'hide', showCancelled: false, showProvisional: false, showRequests: true }
const LINE = { key: 'personal:1:1', linkId: 1, fromAt: 0, toAt: 1, fromDay: 9, fromCut: false, toDay: 10, broken: false }

/** The lines of dependence of the gantt of the tasks of one book, by the hand's order (`groups` put the headings in, which count as lines). */
function linesOf(links, { items = ITEMS, groups = [], labelSplit = true } = {}) {
  const books = [{ name: 'personal', items, links }]
  const table = buildTable({ books, rootId: null, rowKind: 'task', groups, sort: [{ column: 'hand', direction: 'asc' }], columns: null, scope: null, flags: FLAGS, labelSplit, today: TODAY })
  return ganttLinks(books, ganttLines([{ machine: null, table }], { range, pressed: new Map(), openLevels: { goal: true, project: true, task: false }, showCancelled: false, named: false }))
}

describe('the line of a dependence', () => {
  it('runs from the end of the row that comes first to the start of the row that waits, with the places of the rows among the lines and of the days', () => {
    // lines: first (0), then (1)
    expect(linesOf([dependsOn(1, 3, 2)])).toEqual([LINE])
  })

  it('counts a heading as a line, so a row is found at its place when the rows stand under headings', () => {
    // the heading "no label" (0), first (1), then (2)
    expect(linesOf([dependsOn(1, 3, 2)], { groups: ['label'] })).toMatchObject([{ fromAt: 1, toAt: 2 }])
  })

  it('draws a line under each heading that holds both rows, for rows that stand in two places', () => {
    // lines: the PJ (0), the label a (1), first (2), then (3), the label b (4), first (5), then (6)
    const labelled = ITEMS.map((item) => (item.id === 1 ? item : { ...item, labels: ['a', 'b'] }))
    const links = linesOf([dependsOn(1, 3, 2)], { items: labelled, groups: ['project'] })
    expect(links.map(({ fromAt, toAt }) => [fromAt, toAt])).toEqual([[2, 3], [5, 6]])
    expect(new Set(links.map((link) => link.key)).size).toBe(2)
  })

  it('draws none between rows that stand under different headings: other PJs, or other labels of one PJ', () => {
    const twoProjects = [...ITEMS, row(5, 'project', null, 2, 'Q')].map((item) => (item.id === 3 ? { ...item, parent_id: 5 } : item))
    expect(linesOf([dependsOn(1, 3, 2)], { items: twoProjects, groups: ['project'] })).toEqual([])
    const oneLabelled = ITEMS.map((item) => (item.id === 2 ? { ...item, labels: ['a'] } : item))
    expect(linesOf([dependsOn(1, 3, 2)], { items: oneLabelled, groups: ['project'] })).toEqual([])
    // with no heading over them the same two rows are linked
    expect(linesOf([dependsOn(1, 3, 2)], { items: twoProjects })).toHaveLength(1)
  })

  it('is broken when the row that waits starts before the first is done', () => {
    const early = ITEMS.map((item) => (item.id === 3 ? { ...item, start_planned: '2026-12-13' } : item))
    expect(linesOf([dependsOn(1, 3, 2)], { items: early })[0].broken).toBe(true)
  })

  it('is not broken when the row that waits starts on the day the first ends', () => {
    const same = ITEMS.map((item) => (item.id === 3 ? { ...item, start_planned: '2026-12-14' } : item))
    expect(linesOf([dependsOn(1, 3, 2)], { items: same })[0].broken).toBe(false)
  })

  it('is broken when the first ends after the deadline of the row that waits', () => {
    const tight = ITEMS.map((item) => (item.id === 3 ? { ...item, deadline: '2026-12-12' } : item))
    expect(linesOf([dependsOn(1, 3, 2)], { items: tight })[0].broken).toBe(true)
  })

  it('goes up when the row that comes first stands below the one that waits', () => {
    const [line] = linesOf([dependsOn(1, 2, 3)])
    expect(line).toMatchObject({ fromAt: 1, toAt: 0 })
  })

  it('is none for a link that is not a dependence, for a book outside the book, and for a row with no place among the days shown', () => {
    expect(linesOf([{ id: 1, kind: 'related', item_id: 3, other_id: 2 }, dependsOn(2, 3, null, { external_db: 'company' })])).toEqual([])
    const far = ITEMS.map((item) => (item.id === 2 ? { ...item, start_planned: '2025-01-01', due: '2025-01-05' } : item))
    expect(linesOf([dependsOn(1, 3, 2)], { items: far })).toEqual([])
  })

  it('is not broken by days the rows have not set: a row that waits with no start day starts the day it was made, which is not a plan', () => {
    const unplanned = ITEMS.map((item) => (item.id === 3 ? { ...item, start_planned: null } : item))
    expect(linesOf([dependsOn(1, 3, 2)], { items: unplanned })[0].broken).toBe(false)
    // the row that comes first has no day of its end either: it ends where it starts
    const noEnd = ITEMS.map((item) => (item.id === 2 ? { ...item, due: null } : item.id === 3 ? { ...item, start_planned: '2026-12-08' } : item))
    expect(linesOf([dependsOn(1, 3, 2)], { items: noEnd })[0].broken).toBe(false)
  })

  it('is broken all the same when the row that comes first ends past the deadline of the row that waits, whatever its start', () => {
    const late = ITEMS.map((item) => (item.id === 3 ? { ...item, start_planned: null, deadline: '2026-12-12' } : item))
    expect(linesOf([dependsOn(1, 3, 2)], { items: late })[0].broken).toBe(true)
  })
})

describe('the path between bars cut at the edges of the days', () => {
  // The quarter shows 91 days from 12-03: a row may start before them, end after them, or both.
  const DAYS = { first: ['2026-11-01', '2026-12-10'], inside: ['2026-12-10', '2026-12-14'], last: ['2027-02-01', '2027-06-01'], whole: ['2026-11-01', '2027-06-01'] }
  const spanned = (id, days) => ITEMS.map((item) => (item.id === id ? { ...item, start_planned: days[0], due: days[1] } : item))

  it.each(Object.keys(DAYS).flatMap((first) => Object.keys(DAYS).map((waits) => [first, waits])))('never goes left of the end of the first bar as drawn: first %s, waiting %s', (first, waits) => {
    const items = spanned(2, DAYS[first]).map((item) => (item.id === 3 ? { ...item, start_planned: DAYS[waits][0], due: DAYS[waits][1] } : item))
    const links = linesOf([dependsOn(1, 3, 2)], { items })
    expect(links).toHaveLength(1)
    const { points, head } = linkRoute(links[0], { dayWidth: range.dayPx, rowHeight: 28 })
    // a first bar cut at the last day is drawn to short of the edge (its arrow ▶ stands there): the line leaves half a head inside the edge
    const cut = DAYS[first][1] > range.end
    const end = (links[0].fromDay + 1) * range.dayPx - (cut ? HEAD_WIDTH_PX / 2 : 0)
    expect(points[0][0]).toBe(end)
    expect(Math.min(...points.map(([x]) => x))).toBe(end)
    if (cut) expect(Math.max(...[...points, ...head].map(([x]) => x))).toBeLessThanOrEqual(range.days.length * range.dayPx)
  })
})
