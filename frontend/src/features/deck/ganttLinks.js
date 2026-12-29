// The lines of dependence of the gantt: each `depends` link of a book whose two rows stand under the same heading with a bar, as the line from the end
// of the row that has to come first down (or up) into the bar of the row that waits for it. A row that waits for one under another heading, or for one
// with no bar on the chart, gets no line: its title cell names what it waits for (GanttTitle.jsx). A line is `broken` when the row that waits starts
// before the first is done (by days the rows have of their own, not the day they were made), or when the first ends past the waiting row's deadline:
// the lines the gantt is for. No screen, no request.

/**
 * @typedef {object} GanttLink
 * @property {string} key
 * @property {number} linkId the link of the book the line draws
 * @property {number} fromAt the place of the row that comes first among the rows from the top
 * @property {number} toAt the place of the row that waits
 * @property {number} fromDay the place among the days of the last day of the first row's bar
 * @property {boolean} fromCut the first row's bar goes on past the last day shown, so its own end is not on the chart
 * @property {number} toDay the place among the days of the first day of the waiting row's bar
 * @property {boolean} broken
 */

/**
 * @param {import('./boardData.js').Book[]} books
 * @param {import('./ganttLines.js').GanttLine[]} lines every line of the chart, a heading too (a line is one row high); a row in several places is linked under each heading that holds both rows
 * @returns {GanttLink[]} a link whose rows stand under no common heading, or whose row is folded away, left out by the view, outside the days shown or without a bar, has no line
 */
export function ganttLinks(books, lines) {
  const placed = new Map()
  lines.forEach((line, at) => {
    if (line.type !== 'row' || !line.bar || line.bar.edge) return
    if (!placed.has(line.key)) placed.set(line.key, [])
    placed.get(line.key).push({ row: line, at })
  })
  const drawn = []
  for (const book of books) {
    for (const link of book.links) {
      if (link.kind !== 'depends' || link.other_id == null) continue
      const firsts = placed.get(`${book.name}:${link.other_id}`) ?? []
      for (const waits of placed.get(`${book.name}:${link.item_id}`) ?? []) {
        const first = firsts.find((one) => one.row.under === waits.row.under)
        if (!first) continue
        const startsEarly = first.row.span.hasEndDay && waits.row.span.hasStartDay && first.row.span.end > waits.row.span.start
        const pastDeadline = !!waits.row.span.deadline && first.row.span.end > waits.row.span.deadline
        drawn.push({
          key: `${book.name}:${link.id}:${waits.at}`, linkId: link.id, fromAt: first.at, toAt: waits.at, fromDay: first.row.bar.to, fromCut: first.row.bar.cutAfter, toDay: waits.row.bar.from, broken: startsEarly || pastDeadline,
        })
      }
    }
  }
  return drawn
}
