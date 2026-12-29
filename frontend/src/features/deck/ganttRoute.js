// The path of one line of dependence over the gantt, in pixels, with a large arrowhead. No part of the line goes left of the end of the bar that comes
// first. Where the waiting bar starts far enough after that end, the line goes out by a short stub to the right, down (or up) beside the waiting bar and
// into its start from the side. Else it goes down (or up) into the waiting bar: straight from the end of the first bar where the waiting bar starts
// before that end, a step to the right first where it starts at that end or just after. A first bar cut at the last day shown has its end off the chart:
// its line goes down half an arrowhead inside that edge, so that the head is drawn whole. No screen, no request.

export const STUB_PX = 8
export const LEAD_PX = 10
export const HEAD_LENGTH_PX = 9
export const HEAD_WIDTH_PX = 10
// The badge of a line that is broken: a small circle at the left of the arrowhead on the waiting row, and never left of the layer the lines are drawn in.
export const BADGE_RADIUS_PX = 6

/**
 * @param {import('./ganttLinks.js').GanttLink} link
 * @param {{ dayWidth: number, rowHeight: number }} size the width of a day and the height of a row, in pixels
 * @returns {{ points: [number, number][], head: [number, number][], badge: { x: number, y: number } | null }}
 *   `points` is the line from the first bar's end to the base of the arrowhead, `head` the three corners of the arrowhead
 */
export function linkRoute(link, { dayWidth, rowHeight }) {
  const edgeX = (link.fromDay + 1) * dayWidth
  const endX = link.fromCut ? edgeX - HEAD_WIDTH_PX / 2 : edgeX
  const startX = link.toDay * dayWidth
  const fromY = link.fromAt * rowHeight + rowHeight / 2
  const toY = link.toAt * rowHeight + rowHeight / 2
  const sideX = startX - LEAD_PX
  const badgeAt = (right) => (link.broken ? { x: Math.max(right - BADGE_RADIUS_PX, BADGE_RADIUS_PX + 1), y: toY } : null)
  if (sideX >= endX + STUB_PX) {
    const baseX = startX - HEAD_LENGTH_PX
    const points = [[endX, fromY], [sideX, fromY], [sideX, toY], [baseX, toY]]
    const head = [[startX, toY], [baseX, toY - HEAD_WIDTH_PX / 2], [baseX, toY + HEAD_WIDTH_PX / 2]]
    return { points, head, badge: badgeAt(sideX - 3) }
  }
  // Into the middle of the waiting bar's first day (where the dot of a row of one day stands), but never left of the end the line leaves.
  const dropX = link.fromCut ? endX : Math.max(endX, startX + dayWidth / 2)
  const baseY = toY > fromY ? toY - HEAD_LENGTH_PX : toY + HEAD_LENGTH_PX
  const points = dropX > endX ? [[endX, fromY], [dropX, fromY], [dropX, baseY]] : [[endX, fromY], [endX, baseY]]
  const head = [[dropX, toY], [dropX - HEAD_WIDTH_PX / 2, baseY], [dropX + HEAD_WIDTH_PX / 2, baseY]]
  return { points, head, badge: badgeAt(dropX - HEAD_WIDTH_PX / 2 - 1) }
}
