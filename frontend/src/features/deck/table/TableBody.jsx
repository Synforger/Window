// The lines of the table as the headings put them (a line is a row of the table, or what the screen's `renderLine` draws for it, as "your turn" does): each node of the tree `groupRows` made, a heading as a row of the
// table, or a line of a row (the row of two places has a line in each); what is under a heading that is folded is left out. Each stands in the area of lanes at its left (`LinedRow.jsx`). Cards headed by theme of their own
// accord have no lane for the outermost theme (its heading says it), so the rows under no theme are set apart from the last one by a line.

import HeadingRow from './HeadingRow.jsx'
import LinedRow from './LinedRow.jsx'
import { saidAbove as saidOf } from './cardLines.js'
import TableRow from './TableRow.jsx'
import { headingDepth, laneRowsOf } from './laneRows.js'
import { LineContext, useTableBook } from './TableContext.js'

/** @param {{ nodes: import('./groupTree.js').Node[], columns: string[], laneCount?: number }} props `columns` are the columns after the title, `laneCount` the lanes of the whole table (what the nodes need when it is not given) */
export default function TableBody({ nodes, columns, laneCount = headingDepth(nodes) }) {
  const { shut, renderLine, cards, headedByCards, keyOf, saidAbove } = useTableBook()
  const said = cards ? saidOf(nodes, keyOf, saidAbove) : null
  const skipped = headedByCards ? 1 : 0
  const lines = laneRowsOf(nodes, shut)
  const headingAt = headedByCards ? lines.findIndex(({ node }) => node.type === 'heading') : -1
  const apartAt = headingAt < 0 ? -1 : lines.findIndex(({ node, lanes }, at) => at > headingAt && node.type === 'line' && lanes.length === 0)
  return lines.map(({ node, lanes }, at) => {
    const drawn = (
      <LinedRow key={node.id} lanes={lanes.slice(skipped)} count={Math.max(0, laneCount - skipped)} apart={at === apartAt}>
        {node.type === 'heading' && <HeadingRow node={node} open={!shut.has(node.id)} columns={columns} depth={lanes.length - 1} />}
        {node.type === 'line' && (renderLine ? renderLine(node) : <TableRow line={node} columns={columns} />)}
      </LinedRow>
    )
    return said ? <LineContext.Provider key={node.id} value={{ said: said.get(node), row: node.row }}>{drawn}</LineContext.Provider> : drawn
  })
}
