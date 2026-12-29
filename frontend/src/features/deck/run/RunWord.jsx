// The one mark a row of the table takes while it runs: the word "running" beside its title, until its result is looked at. Used by `table/TableCells.jsx`.

import { useTableBook } from '../table/TableContext.js'
import { isRunning } from './runningPlan.js'
import './Run.css'

/** @param {{ item: object }} props */
export default function RunWord({ item }) {
  const { t } = useTableBook()
  // a row of another machine says it too: the mark is only read
  if (!isRunning({ ...item, machine: null })) return null
  return <span className="deck-run-word" data-testid="deck-run-word">{t('deck.run_word')}</span>
}
