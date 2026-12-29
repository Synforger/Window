// The rows the last start would not take, each with why in words, until it is closed. Used by `PickPanel.jsx` and `RunView.jsx`.

import { setRefused, usePick } from './pickState.js'
import { refusalWords } from './runText.js'

/** @param {{ t: Function }} props */
export default function RunRefused({ t }) {
  const { refused } = usePick()
  if (refused.length === 0) return null
  return (
    <div className="deck-run-refused" role="alert" data-testid="deck-run-refused">
      <b>{t('deck.run_refused_title')}</b>
      <ul>{refused.map((line) => <li key={`${line.book}:${line.item}`}>{line.title}: {refusalWords(line.code, t)}</li>)}</ul>
      <button type="button" className="deck-choice deck-run-small" onClick={() => setRefused([])} data-testid="deck-run-refused-close">{t('common.close')}</button>
    </div>
  )
}
