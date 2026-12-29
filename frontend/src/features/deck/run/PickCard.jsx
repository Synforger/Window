// A card of the panel where rows are picked: a picked row with what will happen to it (its estimate, a stop for the operator, a prerequisite that is not
// picked), or a dashed card for a row that is waited for and not picked, with "pick this too" when it can be. Used by `PickPanel.jsx`.

import { asksOperator, hasHours, isEstimated } from './runRows.js'
import { setPicked } from './pickState.js'
import { spanText } from './runText.js'

function pickedLine(card, t) {
  const { item, project } = card.row
  if (asksOperator(item)) return { tone: 'ask', words: t('deck.run_card_ask_stop') }
  if (card.looped) return { tone: 'blocked', words: t('deck.run_card_looped') }
  if (card.stopped) return { tone: 'blocked', words: t('deck.run_card_blocked') }
  if (card.outside) return { tone: 'plain', words: t('deck.run_card_outside') }
  const estimate = isEstimated(item) && hasHours(item) ? spanText(item.estimate_hours, t) : t('deck.run_card_no_estimate')
  return { tone: 'plain', words: project ? [estimate, project].join(t('deck.run_join')) : estimate }
}

function ghostLine(card, t) {
  if (card.kind === 'elsewhere') return t('deck.run_card_elsewhere', { book: card.need.book })
  const { item } = card.row
  if (card.kind === 'going') return item.run ? t('deck.run_word') : t('deck.state_doing')
  if (card.kind === 'unpickable') return t('deck.run_card_unpickable', { state: t(`deck.state_${item.state}`) })
  return t('deck.run_card_unpicked')
}

/** @param {{ card: object, t: Function, style?: object }} props */
export default function PickCard({ card, t, style }) {
  const isGhost = card.kind !== 'picked'
  const title = card.row ? card.row.item.title : card.need.book
  const line = isGhost ? { tone: 'ghost', words: ghostLine(card, t) } : pickedLine(card, t)
  return (
    <div className={`deck-run-card deck-run-card-${line.tone}`} title={title} style={style} data-testid="deck-run-card" data-tone={line.tone}>
      <b>{title}</b>
      <span>
        {line.words}
        {card.kind === 'unpicked' && (
          <> <button type="button" className="deck-run-add" onClick={() => setPicked([card.key], true)} data-testid="deck-run-add">{t('deck.run_card_add')}</button></>
        )}
      </span>
    </div>
  )
}
