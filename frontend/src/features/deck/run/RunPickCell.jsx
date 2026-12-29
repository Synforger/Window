// The first cell of a line of the table: while the operator picks what to run it is the box of the row, else what the table draws there (the state's mark or
// the drag handle). A request and a row of another machine keep the table's. Used by `table/TableRow.jsx`.

import { useTableBook } from '../table/TableContext.js'
import { usePick } from './pickState.js'
import RunPickBox from './RunPickBox.jsx'
import { targetsOfRow } from './runTargets.js'

/** @param {{ row: object, request: boolean, children: import('react').ReactNode }} props */
export default function RunPickCell({ row, request, children }) {
  const { t } = useTableBook()
  const { picking } = usePick()
  if (!picking || request || row.item.machine) return children
  return (
    <div className="deck-table-mark">
      <RunPickBox keys={targetsOfRow(row)} title={row.item.title} t={t} />
    </div>
  )
}
