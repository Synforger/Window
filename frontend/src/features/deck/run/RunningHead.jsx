// The head of "Running", a line for each kind of figure: rows done out of all and the rows left, when the rest is expected to be done, what was spent against
// the estimate, and how many are worked on, wait for the operator or are stuck. With them "Stop" for everything, and a meter of what is done. Used by
// `RunView.jsx`.

import { SpentTokens } from './RunTokens.jsx'

const HALF_HOUR_MS = 1_800_000
// From this hour a time of today is said as one of tonight.
const EVENING_HOUR = 18

/** "Tonight about 22:30": `at` rounded up to the half hour, with the day it falls on, seen from `now`. */
function finishText(at, now, t) {
  const time = new Date(Math.ceil(at / HALF_HOUR_MS) * HALF_HOUR_MS)
  const hour = time.getHours()
  const clock = t(time.getMinutes() === 0 ? 'deck.run_finish_hour' : 'deck.run_finish_half', { hour })
  const today = new Date(now)
  const tomorrow = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1)
  if (time.toDateString() === today.toDateString()) return t(hour >= EVENING_HOUR ? 'deck.run_finish_tonight' : 'deck.run_finish_today', { time: clock })
  if (time.toDateString() === tomorrow.toDateString()) return t('deck.run_finish_tomorrow', { time: clock })
  return t('deck.run_finish_day', { month: time.getMonth() + 1, day: time.getDate(), time: clock })
}

/** When the rest is expected to be done, with the number of rows the time leaves out. */
function FinishLine({ finish, now, t }) {
  return (
    <div className="deck-run-line" data-testid="deck-run-finish">
      <span className="deck-run-fact">{t('deck.run_finish')} <b>{finish.at === null ? t('deck.run_finish_unknown') : finishText(finish.at, now, t)}</b></span>
      {finish.leftOut > 0 && <span className="deck-run-note">{t('deck.run_finish_left_out', { count: finish.leftOut })}</span>}
    </div>
  )
}

/** @param {{ plan: object, now: number, busy: boolean, t: Function, onStop: () => void }} props */
export default function RunningHead({ plan, now, busy, t, onStop }) {
  const { total, done, left, doing, asks, stuck } = plan.counts
  return (
    <div className="deck-run-head" data-testid="deck-run-head">
      <div className="deck-run-lines">
        <div className="deck-run-line">
          <h2>{t(left === 0 ? 'deck.run_head_all_done' : 'deck.run_head', { done, total })}</h2>
          {left > 0 && <span className="deck-run-fact">{t('deck.run_left')} <b>{left}</b></span>}
        </div>
        {plan.finish && <FinishLine finish={plan.finish} now={now} t={t} />}
        <SpentTokens planned={plan.planned} spent={plan.spent} t={t} />
        <div className="deck-run-line">
          <span className="deck-run-fact">{t('deck.run_doing')} <b>{doing}</b></span>
          <span className="deck-run-fact">{t('deck.run_asks')} <b className={asks > 0 ? 'deck-run-amber' : undefined}>{asks}</b></span>
          <span className="deck-run-fact">{t('deck.run_stuck')} <b className={stuck > 0 ? 'deck-run-red' : undefined}>{stuck}</b></span>
        </div>
      </div>
      <span className="deck-run-acts">
        <button type="button" className="deck-choice deck-run-stop" disabled={busy || left === 0} onClick={onStop} data-testid="deck-run-stop">{t('deck.run_stop')}</button>
      </span>
      <span className="deck-run-meter" aria-hidden="true"><i style={{ width: `${(done / total) * 100}%` }} /></span>
    </div>
  )
}
