// A card of "Running": a started row with how it stands. A done card is pressed to show its result; a card at the operator's turn has a button that opens the
// row, where it is answered or marked done. A dashed card is a row that is waited for and does not run. Used by `RunView.jsx`.

import { holderText } from '../holderLabel.js'
import { openRow } from '../sheetState.js'
import { hasQuestion } from './runRows.js'
import { spanText } from './runText.js'

const MS_PER_HOUR = 3_600_000

/** The name a card has room for: the innermost name of a tier, else the words of the holder. The whole name is in the card's tooltip. */
function shortName(holder, words) {
  return holder?.kind === 'tier' && holder.tier.names.length > 0 ? holder.tier.names.at(-1) : words
}

/** What a row being worked on says: who, for how long and the estimate ("45 min / 1.5 h"), as they are (no time left is guessed). */
function doingLine({ item }, who, now, t) {
  const since = item.state_at ? Math.max(0, now - Date.parse(item.state_at)) / MS_PER_HOUR : null
  const words = [
    since === null ? null : spanText(since, t),
    item.estimate_hours === null || item.estimate_hours === undefined ? null : spanText(item.estimate_hours, t),
  ].filter(Boolean)
  return [t('deck.run_card_doing', { who }), words.join(' / ')].filter(Boolean).join(t('deck.run_join'))
}

function lineOf(card, who, now, t) {
  if (card.status === 'done') return t('deck.run_card_done', { who })
  if (card.status === 'later') return t('deck.run_card_later')
  if (card.status === 'ask') return t('deck.run_card_ask')
  if (card.status === 'outside') return t('deck.run_card_outside')
  if (card.status === 'stuck') return t('deck.run_card_stuck')
  if (card.status === 'doing') return doingLine(card.row, who, now, t)
  return t(`deck.state_${card.row.item.state}`)
}

/** @param {{ card: object, t: Function, now: number, withAgent: boolean, style?: object, isOpen: boolean, onResult: (key: string) => void }} props */
export default function RunningCard({ card, t, now, withAgent, style, isOpen, onResult }) {
  if (card.kind !== 'run') {
    const title = card.row ? card.row.item.title : card.need.book
    return (
      <div className="deck-run-card deck-run-card-ghost" title={title} style={style} data-testid="deck-run-card" data-status={card.kind}>
        <b>{title}</b>
        <span>{card.kind === 'going' ? t('deck.state_doing') : t('deck.run_card_stops_here')}</span>
      </div>
    )
  }
  const { item, holder } = card.row
  const whole = holder ? holderText(holder, { t, withAgent }) : ''
  const words = lineOf(card, shortName(holder, whole), now, t)
  const shared = { className: `deck-run-card deck-run-card-${card.status}`, title: [item.title, whole].filter(Boolean).join('\n'), style, 'data-testid': 'deck-run-card', 'data-status': card.status }
  if (card.status === 'done') {
    return (
      <button type="button" {...shared} aria-expanded={isOpen} onClick={() => onResult(card.key)}>
        <b>{item.title}</b>
        <span>{words}</span>
      </button>
    )
  }
  return (
    <div {...shared}>
      <b>{item.title}</b>
      <span>{words}</span>
      {card.status === 'ask' && (
        <button type="button" className="deck-run-answer" onClick={() => openRow(item)} data-testid="deck-run-answer">{hasQuestion(item) ? t('deck.run_answer') : t('deck.run_open')}</button>
      )}
    </div>
  )
}
