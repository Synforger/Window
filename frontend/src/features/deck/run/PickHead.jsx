// The head of the panel where rows are picked: how many, how many start at once, how long until all are done, the tokens, the buttons (those of the zoom too), and the rows that are
// not in those figures, each kind with its number. Used by `PickPanel.jsx`.

import ZoomControl from '../ZoomControl.jsx'
import { EstimatedTokens } from './RunTokens.jsx'
import { spanText } from './runText.js'

const WARNINGS = [['asks', 'deck.run_warn_asks'], ['blocked', 'deck.run_warn_blocked'], ['looped', 'deck.run_warn_looped'], ['unestimated', 'deck.run_warn_unestimated']]

/** @param {{ summary: object, outlook: object | null, big: boolean, busy: boolean, t: Function, onBig: () => void, onRun: () => void }} props */
export default function PickHead({ summary, outlook, big, busy, t, onBig, onRun }) {
  const warnings = WARNINGS.filter(([name]) => summary[name] > 0)
  return (
    <div className="deck-run-head" data-testid="deck-run-pick-head">
      <h2>{t('deck.run_panel_title', { count: summary.count })}</h2>
      {summary.count > 0 && (
        <>
          <span className="deck-run-fact" data-testid="deck-run-immediate">{t('deck.run_immediate')} <b>{t('deck.run_count', { count: summary.immediate })}</b></span>
          {summary.hours > 0 && <span className="deck-run-fact" data-testid="deck-run-hours">{t('deck.run_until_done')} <b>{t('deck.run_about', { value: spanText(summary.hours, t) })}</b></span>}
          <EstimatedTokens tokens={summary.tokens} outlook={outlook} t={t} />
        </>
      )}
      <span className="deck-run-zoom"><ZoomControl t={t} /></span>
      <span className="deck-run-acts">
        <button type="button" className="deck-choice" onClick={onBig} data-testid="deck-run-big">{big ? t('deck.run_shrink') : t('deck.run_widen')}</button>
        <button type="button" className="deck-choice deck-run-primary" disabled={summary.count === 0 || busy} onClick={onRun} data-testid="deck-run-enter">{t(summary.count === 0 ? 'deck.run_tick_first' : 'deck.run_enter')}</button>
      </span>
      {warnings.length > 0 && (
        <span className="deck-run-warn" data-testid="deck-run-warnings">
          {warnings.map(([name, key]) => <span key={name}>{t(key, { count: summary[name] })}</span>)}
        </span>
      )}
    </div>
  )
}
