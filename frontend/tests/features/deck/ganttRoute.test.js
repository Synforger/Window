import { describe, it, expect } from 'vitest'
import { BADGE_RADIUS_PX, HEAD_LENGTH_PX, HEAD_WIDTH_PX, LEAD_PX, STUB_PX, linkRoute } from '../../../src/features/deck/ganttRoute.js'

const SIZE = { dayWidth: 10, rowHeight: 28 }
const link = (extra) => ({ key: 'k', linkId: 1, fromAt: 1, toAt: 3, fromDay: 5, fromCut: false, toDay: 20, broken: false, ...extra })

describe('the path of a line of dependence', () => {
  it('goes out of the end of the first bar, down at the gap before the waiting bar, and into its start from the side', () => {
    const { points, head } = linkRoute(link(), SIZE)
    // the first bar ends at the right edge of day 5 (x = 60); the waiting bar starts at x = 200; rows 1 and 3 have their middles at y = 42 and 98
    expect(points).toEqual([[60, 42], [200 - LEAD_PX, 42], [200 - LEAD_PX, 98], [200 - HEAD_LENGTH_PX, 98]])
    expect(head[0]).toEqual([200, 98])
    expect(head.map(([x]) => x)).toEqual([200, 200 - HEAD_LENGTH_PX, 200 - HEAD_LENGTH_PX])
  })

  it('goes up when the waiting row stands above the first', () => {
    const { points } = linkRoute(link({ fromAt: 3, toAt: 1 }), SIZE)
    expect(points.map(([, y]) => y)).toEqual([98, 98, 42, 42])
  })

  it('keeps its vertical stretch outside both bars: at the right of the first bar\'s end and at the left of the waiting bar\'s start', () => {
    const { points } = linkRoute(link(), SIZE)
    const verticalX = points[1][0]
    expect(verticalX).toBeGreaterThanOrEqual(60 + STUB_PX)
    expect(verticalX).toBeLessThan(200)
  })

  it('goes straight down from the end of the first bar into the waiting bar when that bar starts before the end', () => {
    // the first bar ends at x = 130, the waiting bar starts at x = 100; row 2 has its middle at y = 70
    const { points, head } = linkRoute(link({ fromDay: 12, toDay: 10, toAt: 2 }), SIZE)
    expect(points).toEqual([[130, 42], [130, 70 - HEAD_LENGTH_PX]])
    expect(head).toEqual([[130, 70], [130 - HEAD_WIDTH_PX / 2, 70 - HEAD_LENGTH_PX], [130 + HEAD_WIDTH_PX / 2, 70 - HEAD_LENGTH_PX]])
  })

  it('goes straight up the same way when the waiting row stands above', () => {
    const { points, head } = linkRoute(link({ fromDay: 12, toDay: 10, fromAt: 2, toAt: 1 }), SIZE)
    expect(points).toEqual([[130, 70], [130, 42 + HEAD_LENGTH_PX]])
    expect(head[0]).toEqual([130, 42])
  })

  it('steps to the right and then down into the middle of the first day of a waiting bar that starts at the end or just after it', () => {
    // the next day: the waiting bar starts where the first ends, so no room to come in from the side
    expect(linkRoute(link({ fromDay: 9, toDay: 10 }), SIZE).points).toEqual([[100, 42], [105, 42], [105, 98 - HEAD_LENGTH_PX]])
    expect(linkRoute(link({ fromDay: 9, toDay: 11 }), SIZE).points).toEqual([[100, 42], [115, 42], [115, 98 - HEAD_LENGTH_PX]])
  })

  it('never goes left of the end of the first bar, whatever the days, the width of a day and the way it goes', () => {
    for (const dayWidth of [2, 4, 8, 20, 56]) {
      for (let fromDay = 0; fromDay <= 30; fromDay += 1) {
        for (let toDay = 0; toDay <= 30; toDay += 1) {
          for (const [fromAt, toAt] of [[0, 3], [3, 0]]) {
            const { points } = linkRoute(link({ fromDay, toDay, fromAt, toAt }), { dayWidth, rowHeight: 28 })
            const end = (fromDay + 1) * dayWidth
            expect(points.filter(([x]) => x < end)).toEqual([])
            // and along the line x only grows
            expect(points.map(([x]) => x)).toEqual(points.map(([x]) => x).toSorted((a, b) => a - b))
          }
        }
      }
    }
  })

  it('has a badge at the waiting row, left of the line, only when the line is broken', () => {
    expect(linkRoute(link(), SIZE).badge).toBeNull()
    const { badge } = linkRoute(link({ broken: true }), SIZE)
    expect(badge).toEqual({ x: 200 - LEAD_PX - BADGE_RADIUS_PX - 3, y: 98 })
  })

  it('keeps the badge whole inside the layer when the waiting bar starts at its left edge', () => {
    const { badge } = linkRoute(link({ broken: true, toDay: 0, fromDay: -3 }), SIZE)
    expect(badge.x - BADGE_RADIUS_PX).toBeGreaterThanOrEqual(0)
  })

  it('has the badge of a broken line that goes down left of the arrowhead', () => {
    const { badge } = linkRoute(link({ fromDay: 12, toDay: 10, broken: true }), SIZE)
    expect(badge).toEqual({ x: 130 - HEAD_WIDTH_PX / 2 - 1 - BADGE_RADIUS_PX, y: 98 })
  })

  it('goes down half an arrowhead inside the edge for a first bar cut at the last day shown, so the head stands whole', () => {
    // the last day is place 20: the edge is at x = 210
    const { points, head } = linkRoute(link({ fromDay: 20, toDay: 15, fromCut: true }), SIZE)
    expect(points.map(([x]) => x)).toEqual([205, 205])
    expect(Math.max(...head.map(([x]) => x))).toBe(210)
  })

  it('follows the width of a day', () => {
    const { points } = linkRoute(link(), { dayWidth: 20, rowHeight: 28 })
    expect(points[0][0]).toBe(120)
    expect(points[3][0]).toBe(400 - HEAD_LENGTH_PX)
  })
})
