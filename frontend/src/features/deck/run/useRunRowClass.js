// The tint of a line of the table that is ticked or runs. Used by `table/TableRow.jsx`.

import { rowKey } from '../boardData.js'
import { usePick } from './pickState.js'
import { isRunning } from './runningPlan.js'
import './Run.css'

/** @param {{ item: object }} row @returns {string} the class to add, empty for a row that is neither */
export function useRunRowClass(row) {
  const { picking, picked } = usePick()
  return isRunning(row.item) || (picking && picked.includes(rowKey(row.item))) ? ' deck-run-tinted' : ''
}
