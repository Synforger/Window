// The chart of the gantt: the axis of days (a date over each day the width names), the lines (headings, rows with their bars) in boxes (each theme, with the lines at its left running down through it) and over them the lines of dependence. It reads like a table whose title column stands at the left,
// the same width on a wide screen and a narrow one but for being narrower, while the days scroll. A line reads the table's context of its own table (`contexts`, one for each table of the page), which the table's heading and title parts need.

import { TableContext } from './table/TableContext.js'
import GanttHeading from './GanttHeading.jsx'
import GanttLinks from './GanttLinks.jsx'
import GanttRow from './GanttRow.jsx'
import { isTick } from './ganttRange.js'
import { rowPxOf } from './ganttZoom.js'

// What a letter of a date over the axis takes and what stands before it, at zoom 1 (Gantt.css's `.deck-gantt-day-label`); the days and the letters are zoomed alike.
const LETTER_PX = 6
const LABEL_PAD_PX = 3

/** The words over a day of the axis: the day (with the year's last two digits in front when it is not this year's) for a day or a week, the month for the first of a month. */
function dateText(day, range, today, t) {
  if (range.tick === 'month') return t('deck.gantt_month', { month: Number(day.slice(5, 7)) })
  const [year, month, date] = day.split('-')
  const monthDay = `${Number(month)}/${Number(date)}`
  return today.startsWith(year) ? monthDay : `'${year.slice(2)} ${monthDay}`
}

/** `dateText` over the days that carry one, '' over the others, and '' over the last one where the chart ends before its words do: a date is written whole or not at all. */
function tickText(at, range, today, t) {
  const day = range.days[at]
  if (!isTick(day, range.tick)) return ''
  const text = dateText(day, range, today, t)
  const isLast = !range.days.some((later, index) => index > at && isTick(later, range.tick))
  return isLast && (range.days.length - at) * range.dayPx < text.length * LETTER_PX + LABEL_PAD_PX ? '' : text
}

/** The column a day of the axis stands in; a day that carries a date takes the columns up to the next one. */
function dayColumns(at, days, tick) {
  if (!isTick(days[at], tick)) return at + 1
  const next = days.findIndex((day, index) => index > at && isTick(day, tick))
  return `${at + 1} / ${(next === -1 ? days.length : next) + 1}`
}

/** The lines cut into the boxes `ganttLines.js` gave them, in order. */
function boxesOf(lines) {
  const boxes = []
  for (const line of lines) {
    if (boxes.length === 0 || boxes[boxes.length - 1].box !== line.box) boxes.push({ box: line.box, lines: [] })
    boxes[boxes.length - 1].lines.push(line)
  }
  return boxes
}

/** @param {{ chart: ReturnType<typeof import('./ganttData.js').ganttChart>, contexts: object[], onToggle: (line: import('./ganttLines.js').GanttLine) => void, zoom?: number, today: string, t: Function }} props `onToggle` presses the fold of a heading */
export default function GanttChart({ chart, contexts, onToggle, zoom = 1, today, t }) {
  const { range, lines, links } = chart
  return (
    <div
      className="deck-gantt-chart"
      style={{ '--gantt-days': range.days.length, '--gantt-today': range.todayAt, '--gantt-day': `calc(${range.dayPx}px * var(--deck-zoom, 1))`, '--gantt-row': `${rowPxOf(zoom)}px` }}
      data-testid="deck-gantt-chart"
      data-width={range.width}
    >
      <div className="deck-gantt-axis">
        <span className="deck-gantt-title" />
        <div className="deck-gantt-track deck-gantt-days">
          {range.days.map((day, at) => (
            <span
              key={day}
              className={`deck-gantt-day${isTick(day, range.tick) ? ' deck-gantt-day-tick' : ''}`}
              style={{ gridColumn: dayColumns(at, range.days, range.tick) }}
              title={day === today ? t('deck.gantt_today') : undefined}
              data-testid="deck-gantt-day"
              data-day={day}
              data-today={day === today ? 'true' : undefined}
            >
              <span className="deck-gantt-day-label">{tickText(at, range, today, t)}</span>
            </span>
          ))}
        </div>
      </div>
      <div className="deck-gantt-body" data-testid="deck-gantt-body">
        {boxesOf(lines).map((box) => (
          <div key={`${box.lines[0].section}:${box.box}`} className="deck-gantt-box" data-testid="deck-gantt-box">
            {box.lines.map((line) => (
              <TableContext.Provider key={`${line.section}:${line.type}:${line.id}`} value={{ ...contexts[line.section], toggle: () => onToggle(line) }}>
                {line.type === 'row' ? <GanttRow line={line} today={today} t={t} /> : <GanttHeading line={line} t={t} />}
              </TableContext.Provider>
            ))}
          </div>
        ))}
        <GanttLinks links={links} rowCount={lines.length} rowHeight={rowPxOf(zoom)} dayCount={range.days.length} dayPx={range.dayPx * zoom} />
      </div>
    </div>
  )
}
