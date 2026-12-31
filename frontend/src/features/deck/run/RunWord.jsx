// The one mark a row of the table takes while it runs: the word "running" beside its title, until its result is looked at, or "stopped" in red for a row that
// could go and nobody moves (`run.stuck`). While rows are picked the first cell of the line says "running" instead (`RunPickCell.jsx`). Used by `table/TableCells.jsx`.

import { useTableBook } from '../table/TableContext.js'
import { usePick } from './pickState.js'
import { isRunning } from './runningPlan.js'
import { startedAs } from './runRows.js'
import './Run.css'

/** @param {{ item: object }} props */
export default function RunWord({ item }) {
  const { t } = useTableBook()
  const { picking } = usePick()
  if (picking && startedAs(item) === 'run') return null
  // a row of another machine says it too: the mark is only read
  if (!isRunning({ ...item, machine: null })) return null
  const { stuck } = item.run
  return <span className={stuck ? 'deck-run-word deck-run-word-stuck' : 'deck-run-word'} data-testid="deck-run-word">{t(stuck ? 'deck.run_word_stopped' : 'deck.run_word')}</span>
}
