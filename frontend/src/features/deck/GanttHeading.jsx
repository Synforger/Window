// A line of the gantt that is not a row: the heading the face stacks (the table's heading, with its fold and how many rows it holds, and over the days a thin bar of its level's colour that sums
// up the rows under it) and the name of a machine over its rows. Each is one row high, as a row is, with the lines of the levels above it at the left (ganttGuides.js).

import GanttBar from './GanttBar.jsx'
import MachineHeading from './MachineHeading.jsx'
import { guideStyle } from './ganttGuides.js'
import TableHeading from './table/TableHeading.jsx'

/** @param {{ line: import('./ganttLines.js').GanttLine, t: Function }} props a heading or a machine's name */
export default function GanttHeading({ line, t }) {
  const { type, node } = line
  return (
    <div className={`deck-gantt-row deck-gantt-row-${type}${type === 'heading' ? ` deck-gantt-row-heading-${node.group}` : ''}`} data-testid={`deck-gantt-${type}`} data-group={type === 'heading' ? node.id : undefined}>
      <div className="deck-gantt-title" style={guideStyle(line.guides, type === 'heading' ? line.guide : null)}>
        {type === 'heading' && <TableHeading node={node} open={line.open} />}
        {type === 'machine' && <MachineHeading machine={line.machine} t={t} />}
      </div>
      <div className="deck-gantt-track">
        {line.bar && <GanttBar line={line} />}
      </div>
    </div>
  )
}
