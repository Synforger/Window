// The button of the bar that starts picking what to run, and leaves it again. Picking is done in the table, so a press from another view opens the table. Used by `TaskBar.jsx`.

import { useSeats } from '../seatState.js'
import { TABLE } from '../table/viewShape.js'
import { startPicking, stopPicking, usePick } from './pickState.js'
import './Run.css'

/** @param {{ t: Function }} props */
export default function RunStartButton({ t }) {
  const { picking } = usePick()
  const { taskView, choose } = useSeats()
  const isPicking = picking && taskView === TABLE
  const press = () => {
    if (isPicking) return stopPicking()
    choose({ taskView: TABLE })
    return startPicking()
  }
  return (
    <button type="button" className="deck-choice deck-run-start" aria-pressed={isPicking} onClick={press} data-testid="deck-run-start">
      {isPicking ? t('deck.run_cancel') : t('deck.run_start')}
    </button>
  )
}
