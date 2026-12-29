// The name of the view "Running" in the bar: how many of the started rows are done out of all, and how many need the operator's eyes (their turn, or stuck),
// which colours the button (Run.css). Used by `TaskBar.jsx`.

import { useMemo } from 'react'
import { runningPlan } from './runningPlan.js'
import { useRunIndex } from './useRunIndex.js'
import './Run.css'

/** @param {{ t: Function }} props */
export default function RunTabLabel({ t }) {
  const index = useRunIndex()
  const { total, done, asks, stuck } = useMemo(() => runningPlan(index).counts, [index])
  const eyes = asks + stuck
  return (
    <span className={eyes > 0 ? 'deck-run-tab-eyes' : undefined} data-testid="deck-run-tab">
      {t('deck.task_view_run')}
      {total > 0 && ` ${done}/${total}`}
      {eyes > 0 && t('deck.run_tab_check', { count: eyes })}
    </span>
  )
}
