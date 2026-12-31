// The first cell of a line of the table: while the operator picks what to run it is the box of the row, or for a task that was started already the word for how
// it goes, or nothing; else what the table draws there (the state's mark or the drag handle). A row of another machine keeps the table's. Used by `table/TableRow.jsx`.

import { useTableBook } from '../table/TableContext.js'
import { usePick } from './pickState.js'
import RunPickBox from './RunPickBox.jsx'
import { startedAs } from './runRows.js'
import { targetsOfRow } from './runTargets.js'

const STARTED_WORDS = { run: 'deck.run_word', doing: 'deck.run_word_doing' }

/** @param {{ row: object, children: import('react').ReactNode }} props */
export default function RunPickCell({ row, children }) {
  const { t } = useTableBook()
  const { picking } = usePick()
  if (!picking || row.item.machine) return children
  const started = startedAs(row.item)
  return (
    <div className="deck-table-mark deck-run-cell">
      {started
        ? <span className="deck-run-started" data-testid="deck-run-started">{t(STARTED_WORDS[started])}</span>
        : <RunPickBox keys={targetsOfRow(row)} title={row.item.title} t={t} />}
    </div>
  )
}
