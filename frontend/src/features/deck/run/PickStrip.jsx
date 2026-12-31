// What a phone shows in place of the panel of picking: the figures in one line, a second line only when something will not start, was not counted or could not be
// started, and the start button. Pressing the lines opens the rails over the whole view. The figures are read from `pickPlan`'s summary, none is computed here;
// a time or tokens with nothing to count are left out, the second line saying why.
// Used by `PickPanel.jsx`.

import { Fragment } from 'react'
import { accountName } from '../accountUse.js'
import { pctText } from '../listFormat.js'
import { spanText } from './runText.js'

const WARNINGS = [['asks', 'deck.run_strip_asks'], ['outside', 'deck.run_strip_outside'], ['blocked', 'deck.run_strip_blocked'], ['looped', 'deck.run_strip_looped'], ['unestimated', 'deck.run_strip_unestimated']]

/** The tokens, the account named only when they are split between two or more. */
function tokenWords(tokens, t) {
  return tokens.map(({ account, pct }) => {
    const value = pct === null ? t('deck.share_unconvertible') : t('deck.run_about', { value: pctText(pct) })
    const name = tokens.length > 1 ? t('deck.run_tokens', { account: accountName(account, t) }) : t('deck.run_strip_tokens')
    return `${name} ${value}`
  })
}

/** The words side by side, a line breaking only between two of them. */
function joined(words, t) {
  return words.map((word, at) => (
    <Fragment key={word}>
      {at > 0 && t('deck.run_join')}
      <span>{word}</span>
    </Fragment>
  ))
}

/** @param {{ summary: object, refusedCount: number, failure: string | null, busy: boolean, t: Function, onOpen: () => void, onRun: () => void }} props */
export default function PickStrip({ summary, refusedCount, failure, busy, t, onOpen, onRun }) {
  const nothingPicked = summary.count === 0
  const figures = nothingPicked ? [] : [
    t('deck.run_strip_count', { count: summary.count }),
    ...(summary.hours > 0 ? [t('deck.run_about', { value: spanText(summary.hours, t) })] : []),
    ...tokenWords(summary.tokens, t),
  ]
  const notes = WARNINGS.filter(([name]) => summary[name] > 0).map(([name, key]) => t(key, { count: summary[name] }))
  if (refusedCount > 0) notes.push(t('deck.run_strip_refused', { count: refusedCount }))
  if (failure) notes.push(t('deck.run_failed', { code: failure }))
  return (
    <>
      <div aria-live="polite">
        {(figures.length > 0 || notes.length > 0) && (
          <button type="button" className="deck-run-strip-open" title={t('deck.run_widen')} onClick={onOpen} data-testid="deck-run-strip-open">
            {figures.length > 0 && <span className="deck-run-strip-figures" data-testid="deck-run-strip-figures">{joined(figures, t)}</span>}
            {notes.length > 0 && (
              <span className={`deck-run-strip-notes${failure ? ' deck-run-strip-failed' : ''}`} data-testid="deck-run-strip-notes">
                <b aria-hidden="true">! </b>{joined(notes, t)}
              </span>
            )}
          </button>
        )}
      </div>
      <button type="button" className="deck-choice deck-run-primary" disabled={nothingPicked || busy} onClick={onRun} data-testid="deck-run-enter">
        {t(nothingPicked ? 'deck.run_tick_first' : 'deck.run_enter')}
      </button>
    </>
  )
}
