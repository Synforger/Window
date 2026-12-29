// The head of "Running": done out of all, how many are worked on, wait for the operator or are stuck, the tokens, the time since the first start, "Stop" for
// everything, and a meter of what is done. Used by `RunView.jsx`.

import { SpentTokens } from './RunTokens.jsx'
import { spanText } from './runText.js'

const MS_PER_HOUR = 3_600_000

/** @param {{ plan: object, now: number, busy: boolean, t: Function, onStop: () => void }} props */
export default function RunningHead({ plan, now, busy, t, onStop }) {
  const { total, done, doing, asks, stuck } = plan.counts
  return (
    <div className="deck-run-head" data-testid="deck-run-head">
      <h2>{t(done === total ? 'deck.run_head_all_done' : 'deck.run_head', { done, total })}</h2>
      <span className="deck-run-fact">{t('deck.run_doing')} <b>{doing}</b></span>
      <span className="deck-run-fact">{t('deck.run_asks')} <b className={asks > 0 ? 'deck-run-amber' : undefined}>{asks}</b></span>
      <span className="deck-run-fact">{t('deck.run_stuck')} <b className={stuck > 0 ? 'deck-run-red' : undefined}>{stuck}</b></span>
      <SpentTokens planned={plan.planned} spent={plan.spent} t={t} />
      {plan.since && <span className="deck-run-fact">{t('deck.run_since', { time: spanText(Math.max(0, now - Date.parse(plan.since)) / MS_PER_HOUR, t) })}</span>}
      <span className="deck-run-acts">
        <button type="button" className="deck-choice deck-run-stop" disabled={busy || done === total} onClick={onStop} data-testid="deck-run-stop">{t('deck.run_stop')}</button>
      </span>
      <span className="deck-run-meter" aria-hidden="true"><i style={{ width: `${(done / total) * 100}%` }} /></span>
    </div>
  )
}
