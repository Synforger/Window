// The box of a heading of the table, which ticks everything under it. Only while the operator picks what to run, and only in a table of rows (not in one whose
// lines a screen draws itself, as "your turn" does). Used by `table/HeadingRow.jsx`.

import { useTableBook } from '../table/TableContext.js'
import { usePick } from './pickState.js'
import RunPickBox from './RunPickBox.jsx'
import { targetsOfHeading } from './runTargets.js'

/** The words a heading is named by in the label of its box: the title of the row it stands for, else its value. */
const titleOf = (node) => node.value?.title ?? String(node.value ?? '')

/** @param {{ node: import('../table/groupTree.js').Heading }} props */
export default function RunHeadingPick({ node }) {
  const { t, renderLine } = useTableBook()
  const { picking } = usePick()
  if (!picking || renderLine) return null
  return <RunPickBox keys={targetsOfHeading(node)} title={titleOf(node)} t={t} />
}
