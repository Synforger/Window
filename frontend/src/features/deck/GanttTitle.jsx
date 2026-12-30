// The title cell of a row of the gantt, the table's own parts in a line of one row's height: the mark of its state, the level tag and the title pressed to open the row (with the way up through its own kind, a theme in a theme),
// after the lines of the levels above it at the left (ganttGuides.js). A milestone names the PJs tied to it after its title; the milestone a PJ works toward is told by the headings and the bars, not by a tag.
// A row that waits for one no line of dependence reaches it from (another heading, no bar on the chart) names it after its title, in the table's words. What else the table keeps under a title and in
// its other columns is left out: the gantt's row is one line, and what follows the title is cut to "…" where the column is narrow.

import { isClosed } from './boardData.js'
import { guideStyle } from './ganttGuides.js'
import { blockersOf } from './listStats.js'
import { blockerText } from './RowNotes.jsx'
import PlacesMark from './table/PlacesMark.jsx'
import { KindTag, MarkCell, TitleLine } from './table/TableCells.jsx'
import { useBookReads, useTableBook } from './table/TableContext.js'

/** The rows and books a task still waits for that no line of dependence shows, in the words of the table's own line under a title (the holder left out: the column has no room). */
function WaitsFor({ line }) {
  const table = useTableBook()
  const facts = useBookReads(line.item)?.facts
  if (!facts || isClosed(line.item)) return null
  const links = facts.links.filter((link) => !line.arrows.has(link.id))
  // `wait` and `hold` are words about the task itself, not a row of Deck.
  const words = blockersOf(line.item, { ...facts, links }).filter((blocker) => blocker.kind === 'row' || blocker.kind === 'book').map((blocker) => blockerText({ ...blocker, holder: null }, table)).join(' / ')
  return words ? <span className="deck-gantt-waits" title={words} data-testid="deck-gantt-waits">{words}</span> : null
}

/** @param {{ line: import('./ganttLines.js').GanttLine, label: string }} props `label` is the whole title and its days, which the cell names in its title attribute whatever the column cuts */
export default function GanttTitle({ line, label }) {
  const { projects = [] } = line
  const names = projects.map((project) => project.title).join(' / ')
  return (
    <span className={`deck-gantt-title deck-gantt-level-${line.level}`} style={guideStyle(line.guides, line.level)} title={label} data-testid="deck-gantt-title" data-level={line.level}>
      <MarkCell row={line.row} draggable={false} />
      <KindTag row={line.row} />
      <TitleLine row={line.row} />
      <PlacesMark count={line.places} compact />
      <WaitsFor line={line} />
      {names && <span className="deck-gantt-milestone-projects" title={names} data-testid="deck-gantt-milestone-projects">{names}</span>}
    </span>
  )
}
