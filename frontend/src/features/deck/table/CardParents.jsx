// The rows a card's row is a part of, as small words at the head of the line under its title: each is pressed to open its page, several stand in the order the face chose for the places. Used by `CardCells.jsx`
// and `../RowCells.jsx`.

import { Fragment } from 'react'
import { useDisplay } from '../displayState.js'
import { openRowTarget } from './openRowTarget.js'
import { orderPlaces } from './placeOrder.js'

/** @param {{ parts: object[], kind: string, t: Function }} props `parts` are rows of one `kind` (theme, milestone or project); nothing is drawn for none */
export default function CardParents({ parts, kind, t }) {
  const { placeOrder } = useDisplay()
  if (parts.length === 0) return null
  return (
    <span className="deck-card-parents" data-testid="deck-card-parents">
      {orderPlaces(parts, placeOrder[kind]).map((part, at) => (
        <Fragment key={part.id}>
          {at > 0 && t('deck.card_parent_join')}
          <button type="button" className="deck-card-parent" title={part.title} onClick={() => openRowTarget(part)} data-testid="deck-card-parent">{part.title}</button>
        </Fragment>
      ))}
    </span>
  )
}
